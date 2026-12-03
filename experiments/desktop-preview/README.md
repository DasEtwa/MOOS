# MOOS Desktop Preview

An opt-in workshop prototype for the first visual flow: sprout on boot,
a single masked demo-code field with a submit arrow, and a tiny desktop with
a full-width taskbar against a black background. The logo has the same position in both boot and sign-in views. There
is only one demo account, so there is no account-switch button.

From this directory, with the MOOS Rust toolchain:

```sh
cargo run --locked
cargo test --locked
cargo clippy --locked --all-targets -- -D warnings
```

The native window uses the pinned public OxideGUI Win32 backend. On any
supported Cargo host, including Linux, use `cargo run --locked -- --frames
preview-frames` to render the three screens and the expanded search headlessly. `--smoke` on Windows
runs through boot, sign-in and desktop, then exits. The native preview is
fixed-size for this first slice.

- Enter or click the arrow. The only demo code is **moos**. Do not enter a
  real password. This does not authenticate, create accounts, use the
  clipboard, persist credentials, or connect to a MOOS instance.
- Power opens a menu that only restarts or stops **the simulation**.
  Settings can reduce the boot motion. Tab/Shift+Tab moves focus; Escape
  closes dialog menus.
- The taskbar shows a sample clock and a Wi-Fi icon, with no network label.
  Use `cargo run --locked -- --lan-demo` to preview the Ethernet plug instead.
  Both indicators are simulated, not live system data.
  Click the magnifying glass to search the local demo app names. Enter opens
  the first match as a placeholder, and Escape collapses the field. The pinned
  Files and Settings icons open placeholders directly. A Power menu on the left
  offers sign-out, restart and shutdown of the simulation. Clock and network are
  on the right.

The colors and original PNG marks are loaded from `theme/` at runtime.
Pass `--theme DIRECTORY` to select another local package with the same
fixed filenames and palette keys. `python generate_art.py` reproduces the
bundled PNGs; it is not needed to build or run. The first Cargo build gets a
pinned public dependency; running the built prototype does not download
anything or require a network connection.

The screen state in `src/session.rs` has no OxideGUI types. It is a model
for a future GUI/TUI connection, not a production session contract. The demo
is a separate Cargo workspace and is not included in the MOOS boot image.
No changes to the installer, rootfs, boot sequence, tty login, Gateway, or
privilege boundaries. Real graphical login, native Linux output, TUI and
verified first-boot package delivery are future work.
