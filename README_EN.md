# Court-evidence-booklet

**Chinese evidence-binder tooling** (internal/command name: `ebianji`): court-compliant page numbering, text-based exhibit catalogs, programmatic seam seal (骑缝章), and SHA-256 chain-of-custody manifests. Fully local — zero network requests.

[![Release](https://img.shields.io/badge/release-v0.1.0-blue)](../../releases) [![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

简体中文 | [English](#why)

## Why

In Chinese civil litigation, evidence must be submitted as bound exhibits with page numbers, per-evidence-group catalogs, and an anti-tampering **seam seal** (骑缝章): a stamp sliced into N strips, one strip per page edge, which only reconstructs into the full stamp when every page is intact — the Chinese counterpart to Bates numbering's integrity role, but with no good programmatic equivalent. Rules also conflict in practice: some courts require per-group numbering at the bottom-right, while archive rules (法〔2013〕283号) renumber the whole volume top-right at ≤200 pages per volume, and inserted exhibits need "page-1" style sub-numbering. Manual work, no decent tool — so this exists.

## Features

- **Dual-mode numbering**: per-group restart (bottom-right) or continuous volume numbering (top-right)
- **Text-based exhibit catalog** (no table images — courts require OCR-able catalogs)
- **"Page-1" insertion numbering** for supplemental exhibits (`files[].label: "2-1"`)
- **Programmatic seam seal**: stamp image sliced into N strips, one per page right edge
- **SHA-256 chain-of-custody manifest** (CSV)
- **Auto volume split** at group boundaries beyond 200 pages
- **Ink conflict auto-fit** (`--auto-fit`): detects ink near the stamp zone — including on **scanned pages via pixel analysis** — and proportionally rescales the page to leave a clean margin band, so stamps never cover content (no corner-hopping, no white-box masking)

**Zero network requests**: evidence never leaves the machine; hashes let anyone verify output against sources.

## Quick start

Download `ebianji.exe` from [Releases](../../releases) (Windows, no Python needed), or run from source with `pymupdf` + `pillow`:

```
ebianji demo mydemo
ebianji check mydemo/config.json
ebianji build mydemo/config.json -o mydemo/binder --auto-fit
```

## Screenshots

Programmatic seam seal — each strip on a page edge; assembling pages rebuilds the full stamp:

![seal reassembly](docs/seal-reassembly.png)

Ink-fit before/after — content flush to the page edge vs. auto-rescaled with a clean stamp band:

![inkfit](docs/inkfit-before-after.png)

## Technical notes

- Rotated-page trap: PyMuPDF's `insert_image` does not compensate `/Rotate`, silently placing stamps at the wrong position — fixed via `derotation_matrix`, verified pixel-level
- Ink detection: text blocks + images + vector drawings when a text layer exists; raster pixel analysis for scans
- The seal-slicing and deterministic-output design drew on [amagi-binder](https://github.com/amagilabs/amagi-binder) (MIT)

## Limitations

- Page numbers on rotated pages render rotated 90° (correct position, upright orientation pending)
- Arbitration rules not yet verified; always defer to the accepting court's requirements (a disclaimer is printed in every binder)

## License

MIT
