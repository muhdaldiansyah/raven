# Source ledger

This is a manual evidence diagnostic. The source of record is each pinned PDF, identified by ID, URL, byte count and SHA-256 in the parent [manifest](../manifest.json). Only four entries marked development are used. The [canonical file](evidence.json) contains excerpts, with a fixed selection for each source. Each key in `pages` denotes a 1-based physical PDF page. Strings are headings, arrays are complete paragraphs split into sentences, and each table stores ordered cells including empty fields.

I visually checked six PNGs rendered with Poppler `pdftoppm` 26.05.0 before comparing formats. These hashes identify the images I inspected. Re-rendering on another build can change pixels. The PDF digests and frozen transcripts are the portable inputs.

| ID | Page | Included region | PNG SHA-256 |
| --- | ---: | --- | --- |
| http3 | 21 | First two complete paragraphs before the graceful-shutdown example | f16477a1a3e43f84c50908353f4f053a70737270ee839fbfadfe1a5024c4c6ba |
| http3 | 24 | Paragraph immediately before §6.2.1 through the paragraph ending “Section 8.” | 266863c06ca020cd0041fe975dda0e6e2f9c7c800ae5fefe5ac5580370aa0cb0 |
| http3 | 34 | §8.1 from heading through the last entry on that page | 86a9413d3fe2095639506dcee76d731e8f5c593d29aeccbc183271fc691b8567 |
| treaty-116-1 | 9 | All three English articles, printed folio 3 | 2441863066d694eb1813bec0a3274211c76cde0a9437b8ecf0b7b79b5d274589 |
| fed2024 | 3 | Entire H.4.1 Table 1A including the note and all four footnotes | 6c540e028dd016e6493545fc084ea05150e970c413c7b61be90454af07d45aaa |
| transformer | 8 | Table 2 caption and entire Model and BLEU panel, §6 and §6.1 headings and first two §6.1 paragraphs | a35679057d917e05cecbd0a5577bc86543ed7bcdcb85e094a2ed72b164d285ba |

## Verification decisions

- The RFC rendering connects each MAY, MUST and MUST NOT with the surrounding words. Retain the general stream rule, its exception and every definition on the selected part of page 34. These are new application questions. The earlier H34 extraction comparison changed the location of a prohibition.
- The accession page is a scan inside a printed frame. I also inspected a 230 dpi crop. The running page number, frame, stamp and printer marks are outside the articles. Article III on archival deposit is retained alongside Articles I and II on accession and entry into force.
- Table 1A has five leaf columns. Square brackets encode the spans of “Averages of daily figures” (columns 2–4) and “Change from week ended” (3–4). Wednesday stands alone. Keep indentation for original subrows in both versions. Coalesce sign and digits, use ASCII minus, preserve commas, and write the four note markers as Unicode superscripts. Neither zeros nor signed changes are blank. The custody and lending rows have different scope.
- The paper projection excludes the two training cost columns as a unit in both arms. The BLEU heading spans EN-DE and EN-FR, in that order. Three original cells are blank. The score in the big row and the one in the English-to-French paragraph differ in the original render. Both are retained without editorial cues. `P_drop` linearizes the printed subscript. Section 5.4 material between the table and results is outside the selection.
- Line wraps, typographic emphasis and link colours are removed equally. I cross-checked all digital prose after whitespace folding with `pdftotext -layout`. The only difference was the subscript. I checked the tables and scanned articles visually. This is one review and does not certify a production extractor.

Recreate the renders from the repository root with the pinned development PDFs in place.

```sh
cd benchmarks/document_understanding
mkdir -p runs/ir-review
for pair in "http3 21" "http3 24" "http3 34" "treaty-116-1 9" "fed2024 3" "transformer 8"
do
    set -- $pair
    pdftoppm -png -singlefile -scale-to 1550 -f "$2" -l "$2" "corpus/$1.pdf" "runs/ir-review/$1-$2"
done
pdftoppm -png -singlefile -r 230 -f 9 -l 9 -x 468 -y 710 -W 1020 -H 750 corpus/treaty-116-1.pdf runs/ir-review/articles
sha256sum runs/ir-review/*.png
```
