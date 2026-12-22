"""Training and validation code embedded verbatim in the generated Colab notebook."""

import csv
import io
import json
from collections import Counter
from pathlib import Path
import subprocess

from PIL import Image, ImageOps
import torch
from torch import nn
from torch.utils.data import Dataset, DataLoader
from torchvision import models, transforms


class GridCNN(nn.Module):
    def __init__(self, heads):
        super().__init__()
        self.features = nn.Sequential(
            nn.Conv2d(3, 24, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(24, 48, 3, padding=1), nn.ReLU(), nn.MaxPool2d(2),
            nn.Conv2d(48, 64, 3, padding=1), nn.ReLU(), nn.AdaptiveAvgPool2d(3), nn.Flatten())
        self.heads = nn.ModuleDict({name: nn.Linear(64 * 9, len(classes)) for name, classes in heads.items()})

    def forward(self, images, head):
        return self.heads[head](self.features(images))


def build_model(heads, pretrained=False):
    if "number" not in heads:
        return GridCNN(heads)
    weights = models.MobileNet_V3_Small_Weights.DEFAULT if pretrained else None
    model = models.mobilenet_v3_small(weights=weights)
    model.classifier[-1] = nn.Linear(model.classifier[-1].in_features, len(heads["number"]))
    return model


def preprocessing(number, training=False):
    steps = []
    if training:
        if number:
            steps.append(transforms.RandomRotation(180, interpolation=transforms.InterpolationMode.BILINEAR))
        steps.append(transforms.ColorJitter(brightness=.15, contrast=.15))
    if number:
        steps.append(transforms.Resize((128, 128)))
    steps.extend([transforms.ToTensor(), transforms.Normalize([.485, .456, .406], [.229, .224, .225])])
    return transforms.Compose(steps)


class Crops(Dataset):
    def __init__(self, root, rows, classes, training):
        self.root, self.rows, self.classes = root, rows, classes
        self.transform = preprocessing(rows[0]["head"] == "number", training)

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        with Image.open(self.root / row["path"]) as image:
            return self.transform(image.convert("RGB")), self.classes.index(row["class"])


def ocr_number(path, classes, threshold):
    """Use Tesseract's frozen English recognizer. Never repair digits using the answer set."""
    with Image.open(path) as image:
        gray = ImageOps.autocontrast(image.convert("L").resize((256, 256)))
    scores = {}
    for angle in (0, 90, 180, 270):
        buf = io.BytesIO()
        gray.rotate(angle).save(buf, format="PNG")
        result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "8",
                                 "-c", "tessedit_char_whitelist=0123456789", "tsv"],
                                input=buf.getvalue(), capture_output=True, check=True)
        words = [r for r in csv.DictReader(io.StringIO(result.stdout.decode()), delimiter="\t")
                 if r["level"] == "5" and r["text"]]
        if len(words) == 1 and words[0]["text"] in classes:
            value = words[0]["text"]
            scores[value] = max(scores.get(value, 0), float(words[0]["conf"]) / 100)
    if not scores:
        return None, 0.
    best = max(scores.values())
    winners = [value for value in scores if scores[value] == best]
    return (winners[0] if len(winners) == 1 and best >= threshold else None), best


def summarize(rows, reader):
    correct = sum(row[reader] == row["truth"] for row in rows)
    unknown = sum(row[reader] is None for row in rows)
    return dict(correct=correct, incorrect=len(rows) - correct - unknown, unknown=unknown,
                total=len(rows), coverage=1 - unknown / len(rows))


def train_crops(root, output, epochs=10, pretrained=False, run_ocr=False, threshold=.65, ocr_threshold=.5,
                train_percent=None, split_seed=42):
    root, output = Path(root), Path(output)
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if train_percent is not None:
        from .split import assign_games
        assign_games(manifest["samples"], train_percent, split_seed)
    if epochs < 1 or not (0 <= threshold <= 1 and 0 <= ocr_threshold <= 1):
        raise ValueError("Use positive epochs and thresholds between zero and one.")
    torch.manual_seed(42)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    loaders, heads, counts = {}, {}, {}
    for head, classes in manifest["heads"].items():
        rows = {split: [r for r in manifest["samples"] if r["split"] == split and r["head"] == head]
                for split in ("train", "val")}
        counts[head] = {split: dict(Counter(r["class"] for r in data)) for split, data in rows.items()}
        missing = set(classes) - counts[head]["train"].keys()
        if missing or not rows["val"]:
            print("Skipping", head, "missing training classes:", sorted(missing), "validation:", len(rows["val"]))
            continue
        heads[head] = classes
        for split, data in rows.items():
            training = split == "train"
            loaders[head, split] = DataLoader(Crops(root, data, classes, training),
                                               batch_size=32, shuffle=training)
    if not heads:
        raise ValueError("Review every training class and at least one validation crop for a head. See counts above.")
    print(device, counts)
    number = "number" in heads
    model = build_model(heads, pretrained).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=.0003 if number else .001)
    loss_fn = nn.CrossEntropyLoss()
    output.mkdir(exist_ok=True, parents=True)
    best = -1
    for epoch in range(epochs):
        model.train()
        # Small datasets can have a singleton final batch. Keep pretrained running statistics.
        if number:
            for layer in model.modules():
                if isinstance(layer, nn.BatchNorm2d):
                    layer.eval()
        for head in heads:
            for images, labels in loaders[head, "train"]:
                images = images.to(device)
                optimizer.zero_grad()
                logits = model(images) if number else model(images, head)
                loss = loss_fn(logits, labels.to(device))
                loss.backward()
                optimizer.step()
        model.eval()
        predictions, recalls = [], []
        with torch.no_grad():
            for head, classes in heads.items():
                loader = loaders[head, "val"]
                scores = []
                for images, _ in loader:
                    images = images.to(device)
                    logits = model(images) if number else model(images, head)
                    scores.extend(logits.softmax(1).cpu().tolist())
                rows = loader.dataset.rows
                for item, probs in zip(rows, scores):
                    top = max(probs)
                    predictions.append(dict(head=head, path=item["path"], truth=item["class"],
                                            group=item["group_id"], location=item["location"],
                                            candidate=classes[probs.index(top)], confidence=top,
                                            model=classes[probs.index(top)] if top >= threshold else None))
                for cls in classes:
                    matching = [p for p in predictions if p["head"] == head and p["truth"] == cls]
                    if matching:
                        recalls.append(sum(p["candidate"] == cls for p in matching) / len(matching))
        score = sum(recalls) / len(recalls)
        print(f"Epoch {epoch + 1}/{epochs} · validation macro recall {score:.3f}")
        if score > best:
            best, best_epoch, best_rows = score, epoch + 1, predictions
            torch.save(dict(model=manifest["model"], heads=heads, size=manifest["size"],
                            state_dict=model.state_dict(), epoch=best_epoch, threshold=threshold),
                       output / "best.pt")
    readers = ["model"]
    if number:
        readers.append("template")
        if run_ocr:
            readers.append("ocr")
        for result, item in zip(best_rows, loaders["number", "val"].dataset.rows):
            value = item["template"].get("number")
            result["template"] = str(value) if value is not None else None
            if run_ocr:
                result["ocr"], result["ocr_confidence"] = ocr_number(root / item["path"], heads["number"], ocr_threshold)
    metrics = {head: {reader: summarize([r for r in best_rows if r["head"] == head], reader)
                      for reader in readers} for head in heads}
    report = dict(model=manifest["model"], heads=heads, counts=counts, best_epoch=best_epoch,
                  games={item["group_id"]: item["split"] for item in manifest["samples"]},
                  pretrained=number and pretrained, threshold=threshold, ocr_threshold=ocr_threshold,
                  template_sha256=manifest.get("template_sha256"), macro_recall=best,
                  validation=metrics, predictions=best_rows)
    (output / "validation.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(metrics, indent=2))
    return report
