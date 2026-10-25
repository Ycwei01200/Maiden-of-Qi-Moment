# Clockwork PDF — implementation contract

Windows 11 local-only tray desktop utility. Python 3.11+ / PySide6; PyMuPDF, Pillow, python-pptx, python-docx, openpyxl, pywin32 (Windows), optional local Tesseract + Ghostscript. No cloud APIs or document uploads. Never pretend unsupported conversion works.

## User interaction
Autostart after Windows login; no initial window; tray menu settings/quit. Global Tab: short press delivers ordinary Tab; hold 800ms opens animated bronze/crimson Roman-numeral clock with gears on center of cursor screen. Hold and hover; release runs selected category. Center/outside release cancels; Esc cancels. Preserve Shift+Tab and modifier combos. Avoid repeats and stuck keys. Global hook must buffer initial Tab; never leak repeated tabs for long holds. Configurable threshold.

## Shared contracts
- Engine operation signature: run(operation: str, inputs: list[str], output_dir: str, options: dict, progress=None) -> list[str]. progress callback accepts (percent: int, message: str). Fail clearly via exceptions, preserve sources, create unique output names, never silently discard pages. engines/pdf.py handles PDF operations, engines/images.py image operations, engines/office.py Office conversions + PDF editable exports, engines/ocr.py local OCR. Each exports OPERATIONS mapping operation IDs to display names.
- wheel ClockWheel(QWidget): signal selected(str category_id), canceled(); show_for_screen(screen) centers on screen; update_pointer(global_pos), finish_selection(), cancel(). Actual transparent always-on-top 12-sector painted widget, animated original vector gears, no reference character/art asset. Categories in clock order: pdf_export, to_pdf, pdf_images, compress, merge_split, pages, ocr, annotate, protect, images, advanced, settings.
- workbench Workbench(QMainWindow): constructor optional parent; open_category(category_id: str); closing hides by default (tray app). Uses registry API below, worker thread for engine operations; drop files; multiple input, output folder, options, progress, result sizes, open output.
- registry.py provides CATEGORIES: list[dict] each {id,label,roman,operations}; OPERATIONS: dict[str,dict] each {label,category,engine,extensions,options?}; execute(operation, inputs, output_dir, options, progress=None)->list[str] lazy engine dispatch. Agent 6 owns registry; other agents communicate operation IDs.
- platform/hotkey.py HoldTabHook: constructor(on_show, on_release, on_cancel, hold_ms=800); start(), stop(), set_hold_ms(ms). Callbacks originate hook thread; Qt app must bridge signals. Non-Windows safe import, graceful capability message; state machine testable without Win32.
- platform/integration.py helpers set_autostart(enabled), autostart_enabled(), acquire_single_instance(), release_single_instance(), open_path(path), config/history persistence or explicitly coordinate with integrator.

## Ownership
1 PDF + image engines and focused tests. 2 Office + OCR engines and focused tests. 3 clock UI + preview screenshot mode. 4 global key hook + Windows integration + state tests. 5 workbench UI and stylesheet. 6 application integration/registry, installer/build scripts, requirements, user guide, end-to-end tests. Supervisor reviews, writes plan/release assessment, coordinates fixes.

## Delivery and honesty
Deliver runnable source archive, actual wheel screenshot, Windows installer if build environment supports it. Current host Linux cannot validate Office COM, global Windows hook, or Windows executable. Do not label a script or source archive an installer. Provide reproducible Windows build flow if a native installer cannot be built here. OCR offline execution must fail clearly when language data or executable is missing. Conversion quality is best effort; preserve text editability when supported, explicitly label image-only PPT mode. Three compression presets, do not overwrite sources or report size increases as savings.
