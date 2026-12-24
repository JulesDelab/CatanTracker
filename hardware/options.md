# Camera setup and computing options

Decision aid, November 14, 2026. Base Catan is the confirmed first game. The user has a Logitech 720p webcam, reports ample PC performance, can obtain a board, and has no setup-size constraint. No purchase has been made. Dice-luck statistics remain the first outcome, with passive full-board observation and optional later replay.

## Chosen direction

The user selected **A for the prototype**, followed by two deployment paths:

| Stage / audience | Arrangement | Purpose |
| --- | --- | --- |
| First prototype | Existing Logitech 720p USB webcam and available PC; stabilize mounting and light during trials | Establish image requirements, automatic observation and useful dice-luck statistics |
| Individual users | Camera and light with a standalone Pi | One-table system that runs recognition, history, statistics and the local web interface without another computer |
| Multi-table venues / sites | A camera/light node based on ESP32 at each table, sending images to one shared PC | Keep each table's capture device inexpensive while centralizing recognition, history and statistics |

This is the deployment roadmap, not a claim that an arbitrary ESP camera already meets the image requirements. Use the USB prototype to establish the necessary focus, resolution, compression and observation rate, then test an ESP node against the same task. A Pi 5 remains the candidate standalone host pending the detector benchmark. Exact boards, cameras and kit contents are still open.

The earlier 4K-camera suggestion and Pi-offload comparison below remain reference options, not purchase requirements. Start with the owned 720p webcam and determine what its actual images support. More compute cannot guarantee recovery of visual details that were not captured.

Existing physical-game recordings can provide an initial vision dataset before the local capture setup is ready. Validate recognition on the owned webcam during local trials. See the [footage strategy](../vision/PLAN.md#reference-footage-and-dataset-preparation).

## Physical arrangement to try

- One rigid overhead arm/clamp holding a downward-facing camera centered over the board and a visible dice area.
- A diffuse light from the side; add an opposite fill only if shadows or glare justify it. A light built into a kit is not automatically well positioned for board recognition.
- A camera-height trial of roughly 0.8–1.1 m above the table, adjusted to lens and actual framing. This is a design starting range, not a measured requirement or an official Catan board dimension.
- Keep numbered terrain, building type/color and settled dice readable. Full-board framing alone does not guarantee enough detail.
- Leave the option of a second close dice view if the single view cannot cover both scales. Do not buy a second camera before sample images establish the need.

For example, using the Camera Module 3 standard lens's documented horizontal/vertical fields of view of 66/41 degrees, an ideal uncropped view 0.8 m above a flat table spans about 1.04 m by 0.60 m. This follows width = 2 * height * tan(FoV/2); actual sensor modes, cropping and framing must be checked. It is not a guarantee that the whole game or every piece fits or is recognizable. Source: [official camera hardware comparison](https://www.raspberrypi.com/documentation/accessories/camera.html).

## Earlier architecture comparison (reference)

| Option | Capture / connection | Where recognition runs | Argument for it | Main tradeoff |
| --- | --- | --- | --- | --- |
| A. USB camera and computer | A good genuine 4K USB camera with suitable focus, connected by USB | An available laptop/desktop | Simplest initial integration; put money into image quality, mount and light | Computer must be nearby; verify actual camera image quality/modes and cable reach |
| B. Pi camera node and computer | Pi plus Camera Module 3; local recording and images/clips over Ethernet or Wi-Fi | A separate laptop/desktop | Separates camera placement from processing; can later move more processing onto the Pi | Extra device/configuration; compression, transport and buffering need testing |
| C. Pi standalone | Pi 5 plus Camera Module 3; browser displays results over the local network | Pi 5 | Portable dedicated appliance, without requiring a separate computer during play | Available CPU/RAM must handle selected models and encoding; more performance tuning |
| D. ESP camera node and computer | Camera-equipped ESP32-S3 board with PSRAM and compatible sensor; Wi-Fi image transfer | A separate computer | Compact experimental node; may suit an accessory or extra close-up view | Image detail, compression, sustained transfer and firmware work may outweigh savings |

For B, a Pi 5 4GB gives a path toward C, though it is more than a pure capture node needs. A Pi 4 already available could also be tested as a node. Do not buy a Pi 5 purely to relay a USB camera when direct USB is practical. A Zero 2 W is a budget capture-node experiment, not the proposed full-system host: it has 512MB RAM and 2.4GHz Wi-Fi. Source: [Zero 2 W specifications](https://www.raspberrypi.com/products/raspberry-pi-zero-2-w/).

## Computing estimate

These are starting estimates. The vision prototype has board readers and an optional local detector, and sustained runtime for the combined board and dice pipeline still needs measurement.

- The statistics/database/UI are expected to be modest. Camera decoding, full-board detail, recognition models and continuous recording dominate the compute/storage budget.
- **External computer:** a reasonably recent four-core laptop/desktop with 8GB RAM is a candidate starting point for one camera and a lightweight pipeline. Actual CPU generation, video decoding and chosen models matter more than a core-count label alone. A dedicated GPU is not an initial prerequisite, but heavier models or several streams could justify acceleration.
- **Standalone candidate:** Pi 5 4GB for a deliberately optimized single-camera pipeline. Prefer 8GB only if measured memory use or additional model workloads require it; more RAM does not make the CPU run inference faster.
- **ESP:** use as a capture/peripheral candidate, not the planned full-board recognition/statistics host. This is a project suitability judgment, not a claim that all vision is impossible on ESPs.
- Preserve continuous capture for event timing; use cheap motion/quality checks and process selected sharp/stable images or crops. Do not assume every model must run on every full-resolution frame. Exact rates remain experimental, with special attention to short-lived dice views and changes hidden by hands.
- Run recognition during play on the reference PC. Measure capture-to-event delay and backlog before judging whether a standalone host can keep up. Measure recap publication time separately.

Pi 5 provides a 2.4GHz quad-core Cortex-A76 CPU, camera interfaces, USB, Wi-Fi and Gigabit Ethernet. Use an appropriate supply and active cooling for sustained work. Source: [Pi 5 official specifications and accessories](https://www.raspberrypi.com/products/raspberry-pi-5/).

## Camera choice and interfaces

For a Pi-based path, **Camera Module 3 standard, with the normal IR-cut filter** is a sensible first candidate: 12-megapixel stills, autofocus and a less extreme view than the wide version. Focus/exposure/white balance should be stabilized after setup if automatic changes hurt recognition. The standard view needs more mounting height; the wide option can fit tighter spaces but spreads detail across a wider scene. Source: [Camera Module 3 specifications](https://www.raspberrypi.com/products/camera-module-3/).

A Pi camera module uses a CSI ribbon connection to the Pi; it does not plug directly into an ordinary computer USB port. Pi 5 needs a compatible standard-to-mini camera cable. Put the Pi near the camera and run power/network onward, rather than assuming an arbitrarily long camera ribbon. Source: [official camera installation instructions](https://www.raspberrypi.com/documentation/accessories/camera-software.html).

For the ESP option, choose a camera-equipped board with PSRAM rather than a bare ESP board. Espressif's driver documents extra memory needs and camera/Wi-Fi pressure, particularly for raw RGB/YUV. JPEG transfer is a supported starting path, but must preserve enough detail for the board. Source: [official ESP camera driver](https://github.com/espressif/esp32-camera).

## Connection choices

- **USB to computer:** simplest wired camera path for option A. Camera capture and recognition share one host.
- **Ethernet from Pi:** preferred initial remote link if a cable is acceptable; it avoids adding wireless variability while recognition is being debugged.
- **Wi-Fi from Pi/ESP:** practical architecture to test. Wireless data does not remove the need to power the camera node. Keep local recording/buffering where the node supports it, and preserve timestamps so dropped/delayed messages do not shift dice relative to board state.
- **Development files:** replay clips through the same frame input to reproduce a failure or benchmark a change.
- **Bluetooth:** not the proposed main image transport; keep any future use to small control/status data.

Raspberry Pi documents network video streaming, but achievable resolution/bitrate/latency is configuration-dependent. Pi 5 uses software video encoding, which also consumes compute. Avoid assuming simultaneous high-resolution streaming and heavy recognition are free. Source: [official camera streaming and encoding documentation](https://www.raspberrypi.com/documentation/accessories/camera-software.html).

## Order for the selected roadmap

1. **Build one USB-camera/computer prototype using the existing Logitech 720p webcam.** Establish readable dice and board observations, color-based luck statistics, and a reusable processing pipeline. Record supported camera modes and sample images during setup. Measure image quality before proposing a replacement or additional view; PC performance is not a current constraint.
2. **Keep capture replaceable.** USB frames, recorded files and later network frames should feed the same processing engine. Attach source/table/session identity and capture timing at ingestion; do not bake a USB camera into game/statistics logic.
3. **Validate each deployment branch.** For individuals, benchmark the same pipeline on a candidate Pi with its camera. For venues, validate one ESP camera node against the proven observation task, then use two tables to exercise simultaneous capture and session isolation. The order between branches can follow demand; neither must block the other.
4. **Measure multi-table capacity before promising a table count.** A shared PC must handle total decoding, recognition, storage and network load. Test on the intended PC, cameras and network with representative views. Do not multiply a single-camera benchmark and assume all shared resources scale linearly.

## Multi-table implications

- Give each physical table and capture device stable identities, and create a separate session/history for each game. Reconnection must resume the correct table/session and must not mix observations or replay old frames as new events.
- Send capture timestamps, stream/restart identifiers and frame/message sequence numbers with imagery. Map device time to the server timeline; arrival time alone can misalign board changes and dice when networking stalls.
- Keep ESP nodes focused on capture/transfer and basic device health. The shared PC owns game-specific vision, uncertainty, statistics and storage; game-model updates should normally happen there.
- Centralize scheduling and bound queues per table so one stalled/noisy stream cannot starve every other game. Mark late or missing observations honestly; never interrupt players to repair them.
- Evaluate local buffering/recording against actual board memory/storage. It is useful where supported, not guaranteed on every inexpensive ESP module. The shared PC is a common failure point for the venue deployment.
- Measure bytes per image, useful frame rate and sustained network behavior. For image transfer, payload rate is approximately table count times frames per second times average bytes per frame, before transport overhead. These values must come from the capture trials; a target venue capacity is not yet set.
- Each table still needs suitable mounting, illumination and power. Compare total installed cost, including that equipment and network infrastructure, rather than only the ESP board price.

No exact prices, table capacity or performance rates are quoted. Those depend on chosen parts, the detector and venue conditions. The immediate purchase list is for the selected USB prototype; Pi and ESP deployments follow measurements.
