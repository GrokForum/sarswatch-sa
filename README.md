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

Set SARSWATCH_PRIVATE_LISTS, or pass --private-lists to the site builder, to use a JSON file stored outside this repository. The file contains two lists of strings, internal_terms and private_names. The default build is the one used for publication preparation. It fails if the file is not configured, missing, unreadable or inside the repository, or if either list is empty. For a local preview only, --dev allows a build without this file; do not publish development output. Generic filtering remains active in both modes. The pull-request workflow uses the synthetic fixture in tests/fixtures/filtering.json.

The output directory must be build-out in this repository or the public directory of an adjacent sarswatch-site repository. For a site repository at another location, pass --site-repo. The builder refuses to replace a directory containing unrelated files.

## Licence

- Software: [AGPL-3.0](LICENSE).
- Data and text: [CC BY-SA 4.0](LICENSE-DATA). Third-party material and quotations remain under their own terms.
- Separate licences for closed or proprietary use: [COMMERCIAL.md](COMMERCIAL.md).
