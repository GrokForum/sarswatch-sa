# SARS Watch SA

This repository contains code and public aggregate data for SARS Watch SA, a neutral tracker of South Africa's tax base and the South African Revenue Service.

The project uses published aggregate statistics and official records. It does not store individual taxpayer records or private social media post registers.

Website pages are maintained in [sarswatch-site](https://github.com/GrokForum/sarswatch-site).

No website is hosted from this repository.

## Running tests and building the static site

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m sarswatch.build_site --out build-out
```

## Licence

- Software: [AGPL-3.0](LICENSE).
- Data and text: [CC BY-SA 4.0](LICENSE-DATA). Third-party material and quotations remain under their own terms.
- Separate licences for closed or proprietary use: [COMMERCIAL.md](COMMERCIAL.md).
