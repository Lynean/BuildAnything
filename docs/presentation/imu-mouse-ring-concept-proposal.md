# IMU Mouse Ring — Technical Concept Proposal

**Project:** Compact Buttonless Wearable BLE HID Mouse Ring (`imu-mouse-ring`)  
**Status:** Concept & Architecture Proposal (backed by Gate G4 Verified Reference Design, Live Fusion CAD & 3D MuJoCo Physics)  
**Target Active Unit BOM:** `< $20 USD` (`~$16.50–$17.50 / ring`) · **Target Mass:** `≤ 15 g` · **Target Active Runtime:** `≥ 4 h` (`28.4 h` simulated on `45 mAh`)

---

## 1. Executive Summary

Conventional mice anchor users to flat desks and force repeated hand travel off the keyboard. Existing smart rings focus exclusively on passive biometrics. The **IMU Mouse Ring** is a compact, rechargeable, **buttonless index-finger ring** that functions as a standard, **zero-dongle Bluetooth Low Energy (BLE) HID mouse** across Windows, macOS, and Linux.

---

## 2. Problem Statement & Prior Art ("Other Attempts")

### 2.1 The Problem Statement
Knowledge workers, presenters, and mobile/XR users constantly switch between **precision desktop pointing** and **free-space interaction**, yet pointing hardware remains split across two broken compromises:
- **Traditional mice & trackpads** demand a dedicated flat desk footprint and force repetitive wrist travel away from the keyboard — unusable while standing, presenting, commuting, or using AR/XR glasses.
- **Wearable pointer rings** promise always-available, zero-footprint cursor control, **but no existing ring solves all five core constraints simultaneously:**
  1. **Dual-Mode Ergonomics:** Air-only rings cause rapid *"gorilla arm"* fatigue and tremor during desk work; desk-only optical rings become useless the moment you lift your hand.
  2. **The Click-Jitter ("Midas Touch") Paradox:** On a ring, tapping or clicking physically nudges the finger right as the click fires — knocking the cursor off small UI targets or dropping drags prematurely.
  3. **IMU Drift Without Heavy Host ML:** Naive inertial tracking drifts rapidly on a desk (`½·b·t²`), while heavy neural decoders often offload processing to a phone/PC instead of running standalone BLE HID on a tiny MCU.
  4. **Wearable Size & Battery vs. Durability:** Bulky top boxes (`~5 cm`), protruding buttons, and exposed USB-C ports ruin finger comfort and wear out; shrinking to a ring form factor squeezes battery life and detunes the BLE antenna next to skin.
  5. **Cost & Openness:** Commercial smart mouse rings retail at **`$150–$350+`** and lock users into proprietary companion apps or closed firmware.

> **Core Engineering Goal:** Design a **sub-$20 BOM**, compact (`21 × 15 mm` crown), **buttonless, zero-dongle BLE HID mouse ring** that runs on-device, seamlessly combines **In-Air angular control** and **Desk surface displacement**, switches modes cleanly without flicker, decouples click/drag confirmation from accidental motion, and lasts **≥ 4 hours** of active use on a tiny rechargeable cell.

### 2.2 Review of Prior Art & Other Attempts

| Prior Attempt | Sensing Architecture | Interaction Paradigm | Strengths | Why It Still Leaves the Problem Unsolved |
|---|---|---|---|---|
| **Logbar Ring** *(2014, Commercial)* | 6-axis IMU + touch sensor | Mid-air drawn gesture shortcuts | Pioneered wearable ring gesture vision | Bulky industrial design, short battery life, low gesture recognition reliability, air-only — never viable as a daily mouse. |
| **Nod Ring** *(2014, Commercial)* | Multi-IMU + touch bezel | Air pointer + cross-device gestures | Sleek early bezel touch concept, multi-device BLE | Air-only pointing suffers from "gorilla arm" fatigue and cumulative gyro drift; discontinued. |
| **Vanzy** *(Cox Space / Geniest)* | 9-axis IMU + touch surface | Air mouse + gesture ring | Compact form factor, presentation & media control | Primarily optimized for air pointing/media remotes; lacks seamless precision desk-surface tracking and still carries high retail cost (`~$130–$170`). |
| **Padrone Ring** *(Commercial)* | Miniaturized optical camera + IMU | Turns the desk beneath your finger into a trackpad | High desk-surface tracking precision, resting-hand ergonomics | **Desk-only** (requires surface under optical sensor — no free-space air mouse), high BOM complexity/cost (`~$250+`), lacks tactile trackpad boundaries. |
| **MouseRing** *(Shen et al., **ACM CHI 2024**, Tsinghua Pervasive HCI)* | Single 6-axis IMU ring + physics-informed RNN | Turns any physical surface (desk, leg, wall) into an ad-hoc touchpad | Proved calibration-free IMU surface tracking can rival laptop touchpads using kinematic priors + touch-state gating | Research prototype focused on **surface touchpad mode** with host-side RNN inference; does not combine automatic **In-Air ↔ Desk switching**, standalone on-ring BLE HID execution, or a sub-`$20` buttonless productized hardware stack. |
| **Our Proposal: IMU Mouse Ring** | `LSM6DSOXTR` (6-axis IMU w/ on-chip MLC/FSM) + flush left-band touch pad (`M-13`) + optional contactless ToF (`VL53L4CD`) | **Dual-mode In-Air + Desk Surface** with automatic hysteresis switching & touch+IMU fused click/drag/scroll | Combines *MouseRing*'s physics-informed desk ZUPT/ML insights with low-latency In-Air pointing, deterministic `M-13` drag hold/release, on-device standard 5-byte BLE HID, `28.4 h` on 45 mAh, and **`~$17` active BOM** | Must still prove worn-finger desk ZUPT accuracy, Air↔Desk transition rate (`<5%` miss or ToF escalation), RF range on skin, and real `0.15 g` tap calibration in `G5`/`G6` hardware bench testing. |

---

## 3. Dual-Mode Cursor Control: In-Air vs. Desk Control

Users naturally alternate between **precision desk work** (coding, spreadsheets, CAD) and **free-space pointing** (presentations, reclining, tablet/XR control). Supporting both cleanly requires distinct kinematic pipelines anchored to the **ring's circular plane** as the consistent body reference frame.

| Dimension | In-Air Control (Default Startup Mode) | Desk / Surface Control |
|---|---|---|
| **Primary Use Case** | Free-space pointing, presentations, lean-back browsing, mobile/XR | Precision desktop productivity right next to a keyboard without lifting the hand |
| **Motion Quantity** | **Angular velocity / relative orientation change** (yaw → cursor X, pitch → cursor Y) | **2D planar finger displacement** along the tabletop projected onto the ring's circular plane |
| **Sensor Processing** | Direct filtered gyro rate (`ω_yaw`, `ω_pitch`) with deadband, adaptive gain curve, and gravity-aligned roll compensation | Gravity-subtracted linear acceleration (`a_lin`) → **Zero-Velocity Update (ZUPT)** gated integration + stationary velocity reset (or optical/ToF hybrid assist) |
| **Drift Characteristic** | Low — depends only on gyro bias (`≤ 0.005 rad/s`), easily eliminated by 5 s stillness bias tracking (`0 HID counts` simulated over 10 s) | High if naive — accelerometer bias integrates quadratically (`½·b·t²`), making **strict ZUPT stillness resets** and short-stroke segmentation mandatory |
| **Ergonomic Strength** | Effortless wrist/finger micro-rotations, zero desk required | Natural mouse-like muscle memory, arm supported by desk (zero gorilla-arm fatigue) |
| **Failure Mode to Guard** | Hand repositioning ("clutching") moves cursor unintentionally; forearm roll skews horizontal axis | Double-integration runaway drift; lifting finger off desk causes spurious acceleration spikes |

### 3.1 In-Air Control Pipeline
1. **Gravity-Aligned Horizon Projection:** Use the 6-axis complementary/Madgwick attitude estimate (`LSM6DSOXTR` accel + gyro) to project finger angular rates into a gravity-stabilized horizontal/vertical screen frame — so tilting your wrist slightly never turns horizontal sweeps into diagonal cursor paths.
2. **Non-Linear Precision Gain Curve:** Low angular rates map to sub-pixel fine targeting; deliberate fast flicks cross multi-monitor spans smoothly.
3. **Stillness Bias Learner (`R5`):** After detecting stationary variance below threshold, continuously update gyro zero-rate bias so stillness drift stays at `≤ 2 px` over 10 seconds.

### 3.2 Desk / Surface Control Pipeline
1. **Gravity & Tilt Compensation:** Subtract projected gravity `g` in the ring frame before computing planar horizontal acceleration `(a_x, a_y)`.
2. **Stationary Detection & Velocity Reset (ZUPT):** Whenever combined gyro norm + high-pass accel variance drops below the stillness envelope (even during 30–50 ms micro-pauses between strokes), immediately clamp integrated velocity `(v_x, v_y) → (0, 0)` to kill drift accumulation.
3. **Micro-Friction Vibration Cue:** Gliding a fingertip/ring over a desk creates a characteristic high-frequency (30–120 Hz) accelerometer friction signature that cleanly distinguishes active gliding from stationary rest — making ZUPT gating dramatically sharper than free-space estimation.

---

## 4. Automatic Mode Switching (Air ↔ Desk)

Mode switching must feel invisible yet **never flicker mid-click or mid-drag**.

### 4.1 IMU-First Hysteresis State Machine
- **Startup Default:** Always boots into **Air Mode** (safe regardless of hand posture).
- **Sticky Mode Lock:** Mode switches are **strictly inhibited** while dragging, scrolling, or inside an active click gesture.
- **Air → Desk Transition Criteria (all must hold for `T_enter ≈ 200–300 ms`):**
  1. Ring pitch/roll enters a tabletop-parallel posture envelope (palm roughly facing down).
  2. Characteristic soft touchdown deceleration impulse followed by damped Z-axis micro-bounce (finger resting on rigid surface).
  3. Low vertical-axis (`a_z`) sway coupled with planar `(a_x, a_y)` glide spectrum.
- **Desk → Air Transition Criteria (holds for `T_exit ≈ 150–250 ms`):**
  1. Upward lift acceleration pulse (`+a_z`) OR large pitch/wrist elevation outside tabletop envelope.
  2. Loss of surface micro-friction band while angular rate increases.

### 4.2 Contactless ToF Escalation Policy (`VL53L4CD` Class)
Per our verified engineering rule: **evaluate IMU-only switching first** (preserving cost, BOM, and power), and **escalate to the reserved contactless ToF optical window** on the lower ring rim if testing shows:
- `> 5%` missed intentional Air ↔ Desk transitions, **OR**
- **Any** unintended mid-task mode flip.

With a downward-facing miniature `4.4 × 2.4 × 1.0 mm` ToF sensor (`VL53L4CD` on the existing 3.0 V `I2C` bus), mode detection becomes deterministic:
- **Desk Mode:** measured distance `< 12 mm` stable for `150 ms` (finger resting on desk).
- **Air Mode:** measured distance `> 25 mm` for `150 ms` (hand lifted off desk).
- **Hysteresis Deadband (`12–25 mm`):** prevents chatter when hovering near the desk!

---

## 5. Buttonless Input, Gestures, Scrolling & Wake-Up

Removing physical push-buttons (`EVQP7A01P`) and button caps makes the ring **smaller, smooth, splash-resistant, and wear-free**.

### 5.1 Hybrid Sensing: Flush Ring-Band Touch Pad (`M-13`) + Precision IMU Fusion
A thin (`0.3 mm`), curved brushed-copper capacitive electrode (`M-13`, 45° arc × 6 mm wide) sits **flush inside the thumb-facing left arc of the ring band** — right where the thumb naturally rests against the index finger.

| User Gesture | Sensor Signature | Host Mouse Action | Verified Sim Latency |
|---|---|---|---|
| **Single Thumb Tap** | `M-13` touch pulse (`< 200 ms`) **+** `LSM6DSOXTR` tap micro-impulse (`≥ 0.15–0.25 g`) | **Left Click** | `182.7–188.5 ms` *(double-tap wait)* |
| **Double Thumb Tap** | Two qualified taps within `280 ms` | **Right Click** *(optional / configurable)* | `28.8 ms` |
| **Thumb Tap & Hold** | Qualified onset + sustained `M-13` contact (`≥ 300 ms`) → drag motion → lift | **Click-and-Drag + Clean Release** | `5.8–34.6 ms` |
| **Tap + Hold** | Quick tap followed by sustained `M-13` hold | **Toggle Scroll Mode** (Pitch = vertical wheel, Roll = horizontal pan) | `9.6–40.4 ms` |
| **Hand Tremor / Brush** | Capacitive brush without IMU tap impulse, OR IMU shock without `M-13` touch | **Rejected (`0` false clicks)** | `0` false presses |
| **Finger Snap (Wake)** | High-frequency transient (`> 3 g` sharp snap signature on `LSM6DSOXTR` on-chip FSM/MLC) without `M-13` hold | **Wake from Deep Sleep** (without issuing click or scroll) | `< 100 ms` target |

### 5.2 Why Pure IMU Alone vs. Touch+IMU Fusion?
- **Pure IMU-only tap/flex:** Works with zero exterior electrodes, using `LSM6DSOXTR`'s built-in microamp **Machine Learning Core (MLC)** and **Finite State Machine (FSM)**. However, holding a drag steadily without drifting or releasing early is notoriously hard from inertial signals alone.
- **Ring-Band Touch (`M-13`) + IMU Fusion (Selected Primary Architecture):** Gives **100% deterministic hold/release state** for dragging while requiring the IMU micro-impulse at onset to eliminate accidental brush clicks!
- **Optional Future Extensions:**
  - *Scrolling alternative:* Compact tactile rotating outer sleeve with magnetic/optical encoder (explored in `imu-mouse-ring-7a9eb4`) vs. zero-moving-parts pitch/roll scroll (selected for `<$20` buttonless v1).
  - *Two-ring research track:* Comparing single index-finger ring against an optional second ring on the thumb or middle finger to disambiguate pinch clicks and hand-vs-finger motion.

---

## 6. Hardware, Mechanical & Cost Concept (`< $20 / Ring`)

- **Form Factor (Verified in Live Autodesk Fusion):** `21 × 15 mm` low-profile sculpted signet crown blended into a `19 mm` bore / `9 mm` band, snap-fit dorsal cap (zero screws), flush `M-13` left-band copper pad, flush ToF optical window, and 2 flush gold pogo-pin charging contacts (`0.000 mm³` solid overlap verified via `design.analyzeInterference`).
- **Core Electronics (15 Components, 100% Official PDFs, 0 Net Fails):**
  - `MDBT42Q-512KV2` (nRF52832 BLE 5.0 module with integrated antenna)
  - `LSM6DSOXTR` (6-axis IMU with 400 kHz I²C + on-chip MLC/FSM)
  - `BQ25186DLHR` (I²C-programmable LiPo charger) + `NTCG103JF103FT1` (10 kΩ NTC thermal cutoff `0–45 °C`) + `2N7002` hardware inhibit + `TPS7A0230PDBVR` nanopower 3.0 V LDO
  - Compact `401015`-class `45 mAh` direct-solder LiPo (`28.4 h` estimated active runtime under `R9` duty cycle — 7× the `4 h` requirement!)
  - External compact USB-C charging dock (`USB4085-GF-A` + 5.1 kΩ CC resistors) with spring-loaded pogo pins.
- **Active Unit BOM:** **`~$16.50–$17.50 USD / ring`** (down 78% from `$80.35` initial prototype quote via JLCPCB `$2/5` PCBs and LCSC/DigiKey sourcing).

---

## 7. Key Engineering Challenges & Mitigation Plan

| # | Engineering Challenge | Root Cause & Risk | Concrete Mitigation Strategy |
|---|---|---|---|
| **1** | **Desk-Mode Double-Integration Drift** | Even `0.01 g` uncompensated accelerometer bias drifts `~5 cm` in 1 second when integrated twice (`½·a·t²`). | Combine gravity-aligned tilt subtraction, aggressive **ZUPT velocity clamping** on micro-pauses, high-pass desk-glide friction gating, and optional **low-power optical/ToF assist** if IMU-only planar error exceeds target. |
| **2** | **Air ↔ Desk Mode Chatter & False Flips** | Hovering 1 cm above a desk or resting a wrist on a laptop palmrest can confuse IMU-only classifiers. | Implement **asymmetric hysteresis timers** (`250 ms` enter / `150 ms` exit), hard mode lock during clicks/drags, and enforce the **ToF escalation rule** (`VL53L4CD` `<12 mm` vs `>25 mm`) if >5% misses or any unintended flip occurs. |
| **3** | **Tap Impulse Calibration vs. False Clicks** | Our 3D MuJoCo physics simulation already revealed that gentle worn-finger thumb taps generate `0.16–0.20 g`, below a naive `0.25 g` threshold — too high misses gentle clicks, too low triggers on typing/tremor. | Fuse **`M-13` capacitive touch gating** with a lower calibrated IMU onset threshold (`~0.12–0.18 g`), collect real worn-ring Android/prototype traces, and train a tiny on-chip **`LSM6DSOXTR` MLC** classifier. |
| **4** | **Ring Rotation & Anatomical Variability** | Rings twist slightly around the finger during wear; finger sizes vary (`17–22 mm`), shifting IMU axes and thumb reach to `M-13`. | Use an ergonomic subtle flat/D-profile inner comfort contour to resist twist, provide 3D-printed sizing shims/liners, and run a 2-second **"point straight + nod"** software axis-alignment calibration on first wear. |
| **5** | **RF Antenna Detuning on Human Tissue** | Human fingers absorb 2.4 GHz RF energy; placing the `MDBT42Q` ceramic antenna too close to skin or copper pours kills BLE range and raises TX retries/power. | Place the `MDBT42Q` chip antenna at the **top dorsal edge** of the `18 × 12 mm` PCB (farthest from skin, above the LiPo ground plane) with a strict copper keep-out zone and RF range check across Windows/macOS/Linux hosts. |
| **6** | **Single-Tap Latency vs. Double-Tap UX** | Waiting for a double-tap window adds `~180 ms` to single left-clicks (cutting close to the `250 ms` `R6` ceiling once BLE connection interval `7.5–15 ms` is added). | Keep BLE HID connection interval at `7.5 ms`, tighten double-tap window to `160–180 ms` (or offer an optional single-click-only fast mode with `~25 ms` click latency where right-click uses long-hold or secondary gesture). |
| **7** | **Miniaturization, Sweat & Battery Safety** | Fitting PCB + battery + thermistor + pogo pads + touch routing in `21 × 15 mm` while preventing sweat shorts on `M-13` and thermal runaway during charging. | Conformal-coat the PCB, seal `M-13` behind a thin `0.3–0.5 mm` dielectric polymer skin (capacitive sensing works right through PETG!), couple the `10 kΩ` NTC directly to the cell face, and bench-verify `BQ25186` `0–45 °C` cutoff + `≤20 mA` charge current before wearing. |

---

## 8. Phased Validation Roadmap

1. **Phase 1 — Sensor & Algorithm Investigation:** Collect synchronized IMU + surface/air ground-truth datasets (Android USB bridge + prototype ring bench) to quantify Air vs. Desk accuracy, ZUPT drift, and Air ↔ Desk switching confusion matrix; decide whether ToF (`VL53L4CD`) is required under the `5%` rule.
2. **Phase 2 — Prototype v1 Hardware (`G5` Build):** Consolidate `<$20` LCSC/JLCPCB order, fabricate `18 × 12 mm` 2-layer PCB, 3D print `21 × 15 mm` buttonless signet shell, and execute battery safety bench tests (`T12`–`T14`).
3. **Phase 3 — Worn-Ring Verification (`G6` Test):** Tune `LSM6DSOXTR` MLC/FSM tap & finger-snap wake thresholds on real fingers; verify `≤ 250 ms` end-to-end host latency, `≤ 2 px` stillness drift, `≤ 15 g` mass, `≥ 4 h` connected runtime, and seamless BLE HID interoperability across Windows, macOS, and Linux.
