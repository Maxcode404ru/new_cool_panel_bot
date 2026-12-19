# Flag assets

SVG flag files and `catalog.json` are served by `app/api/v1/flags.py`.
Source: the free **Flags** set at <https://nucleoapp.com/app/> (downloaded
2026-12-10). The application never downloads flags at runtime; `catalog.json`
maps two-letter ISO 3166-1 codes (plus ISO 3166-2 codes for the subdivision
flags) to display names and the matching `<code>.svg` file.
