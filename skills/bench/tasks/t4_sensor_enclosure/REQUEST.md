# Request: 3D Printable Sensor Enclosure (`enclosure.sculta`)

Design a single-piece, 3D-printable bottom shell enclosure for a small IMU sensor module using **Sculta** (`sculta-3d`, millimeters) saved as `enclosure.sculta`, and export `enclosure.stl` + studio render `enclosure.png`.

## Required Geometry (Units: mm)
1. **Outer envelope:** Exactly **40 mm (X) × 28 mm (Y) × 14 mm (Z)** (`±0.25 mm` tolerance).
2. **Hollow interior cavity:** Minimum **2.0 mm** side wall and floor thickness (open top cavity so a 36 × 24 mm PCB drops in cleanly).
3. **USB-C cable cutout:** A clean notch/slot on one narrow end wall (X face) at least **10 mm wide × 5 mm tall** reaching through the wall for a USB-C plug.
4. **Two M2 mounting holes or standoffs:** Inside the cavity floor or bottom face (2.2 mm clearance holes or raised standoffs).
5. **Manufacturability & manifold invariants:**
   - Must evaluate cleanly under `sculta eval --unit mm --strict --critique`.
   - Must be **watertight manifold** (`watertight: true`, `non_manifold_edges: 0`, `boundary_edges: 0`).
   - Must be a **single connected solid** (`components: 1` — no floating disconnected pieces).
   - Must actually be hollowed out (total solid volume strictly between **2,500 mm³** and **9,500 mm³** — a solid unhollowed 40×28×14 brick is 15,680 mm³ and fails!).
