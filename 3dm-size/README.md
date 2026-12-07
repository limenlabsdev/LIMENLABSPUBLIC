# 3dm-size

Where do the bytes of a Rhino `.3dm` file go? `3dm-size` reads the file's chunk structure and prints how many bytes each table, each object type, each of the largest objects and each plug-in record takes. It is headless: no Rhino, no `rhino3dm`, no network, standard library only.

This is **v0.1.0 / alpha**. It was tested on synthetic files only, on Linux only: files written by `rhino3dm` (8.35.0 and 9.2.0b2) and hand-built files. **No file written by Rhino itself has been tested**, and nothing has been checked against Rhino's `Audit3dmFile` numbers.

It reports **where** bytes are, not **why**. It does not say what can be removed and it does not change the file.

## Try it

```text
git clone https://github.com/limenlabsdev/LIMENLABSPUBLIC.git
cd LIMENLABSPUBLIC
python -m pip install ./3dm-size
3dm-size your-model.3dm
3dm-size your-model.3dm --top 25
3dm-size your-model.3dm --format markdown > size-report.md
3dm-size your-model.3dm --format json
```

Python 3.10 to 3.14. Without installing: `python -m size3dm your-model.3dm` with `3dm-size/src` on `PYTHONPATH`.

## What the report shows

Real output for `tests/data/mixed_v80.3dm` (six small objects, one layer, one 8 KiB embedded file; written by rhino3dm 8.35.0), `--top 3`:

```text
3dm-size: tests/data/mixed_v80.3dm

File: 32,569 bytes, archive version 80 (Rhino 8 format)
All sizes are bytes as stored in the file, chunk headers included; data inside a chunk may be compressed. This report says where bytes are, not why they are there.

Where the bytes are
  Section                                    Bytes  % of file   Records
  header                                        32       0.10          
  start section                                136       0.42          
  properties                                   177       0.54         3
    revision history                            93       0.29         1
    file name                                   48       0.15         1
    openNURBS version                           12       0.04         1
  settings                                   1,521       4.67        16
    settings attributes                        589       1.81         1
    render settings                            165       0.51         1
    render mesh settings                       162       0.50         1
    analysis mesh settings                     162       0.50         1
    annotation settings                        142       0.44         1
    units and tolerances                        68       0.21         1
  bitmap                                        24       0.07         0
  texture mapping                               24       0.07         0
  material                                      24       0.07         0
  linetype                                      24       0.07         0
  layer                                        269       0.83         1
  group                                         24       0.07         0
  font                                          24       0.07         0
  dimstyle                                      24       0.07         0
  light                                         24       0.07         0
  hatch pattern                                 24       0.07         0
  instance definition                           24       0.07         0
  object                                    17,156      52.68         6
  history                                       24       0.07         0
  user                                      12,994      39.90         2
    plug-in data                            12,905      39.62         1
    plug-in id                                  65       0.20         1
  end of file                                   20       0.06          

Objects: 6 in the object table, 17,132 bytes
  Type                         Count           Bytes       Largest
  brep                             1          12,336        12,336
  surface                          1           2,760         2,760
  extrusion                        1             829           829
  mesh                             1             798           798
  curve                            1             234           234
  point                            1             175           175

  Where the object bytes are
    geometry                            15,317
    geometry user data                       0
    attributes                             309
    attributes user data                   930
    history                                  0
    other                                  576

Largest objects (top 3)
           Bytes  Type                 Layer  Id
          12,336  brep                     0  00000000-0000-4000-8000-000000000006
           2,760  surface                  0  00000000-0000-4000-8000-000000000002
             829  extrusion                0  00000000-0000-4000-8000-000000000004

Plug-in data in the user table (by plug-in id)
          12,970       1 record(s)  16592d58-4a2f-401d-bf5e-3b87741c1b1b (Render Development Kit (RDK) plug-in)

User data attached to objects (by application id)
             906       1 chunk(s)   17b3ecda-17ba-4e45-9e67-a2b8d9be520d (openNURBS library (id used by archives from openNURBS 4))
```

- **Where the bytes are**: every byte of the file is in exactly one named section: the 32-byte header, the start section, each table (properties, settings, bitmap, material, layer, object, history, user, ...), the end-of-file marker and, if present, bytes after it. Indented rows show the largest record kinds inside a table (for example a preview image in the properties table). The sections add up to the file size; the JSON has `file_bytes` and `accounted_bytes` for that.
- **Objects**: the object table split by object type, and all object bytes split into geometry, user data on the geometry, attributes, user data on the attributes, history and other (record framing). **Largest objects** lists the N biggest with their object id and layer index (the object id is what Rhino's `SelID` takes; layer names are not read).
- **Plug-in data in the user table**: one row per plug-in id. A file's **embedded files are stored here**, not in the bitmap table: in the example above the whole 8 KiB file is part of the record under the RDK plug-in id. A name is shown only for ids that the openNURBS source text names (the RDK plug-in and the openNURBS library ids); every other id is shown as a bare GUID.
- **User data attached to objects**, by application id (for example object user text).
- **Problems** (the file structure is damaged or cut off) and **Notes** (for example bytes after the end marker, or an archive version newer than the tested 50 to 90).

All sizes are bytes **as stored**, chunk headers included. Data inside a chunk may be compressed (an embedded file that compresses well takes fewer bytes than its length).

## Options

| Option | Meaning |
|---|---|
| `FILE` | A `.3dm` written by Rhino 5 or newer (archive version 50 or later) |
| `--top N` | List the N largest objects (default 10; 0 for none) |
| `--format text\|markdown\|json` | Output format (default `text`) |
| `--version`, `--help` | |

Exit codes: **0** scanned; **1** scanned, but the file structure had problems (truncated file, bad chunk length, no end-of-file chunk), listed in the report; **2** not scanned (file missing or unreadable, not a `.3dm`, archive version before 50).

### JSON (`3dm-size/1`)

`schema`, `file`, `file_bytes`, `accounted_bytes`, `archive_version`, `rhino_format`, `sections[]` (`name`, `offset`, `bytes`, `percent`, and for tables `typecode`, `records`, `complete`, `children[]`), `objects` (`count`, `record_bytes`, `by_type[]`, `parts`, `top[]` with `id`, `type`, `layer_index`, `offset`, `bytes`, `parts`), `user_data` (`plugin_records[]`, `object_user_data[]`; each row has an id, a `name` or `null`, a count and `bytes`), `errors[]`, `notes[]`. Changes after 0.1.0 will be additive.

## What it does not do

- It does not decode geometry, count vertices or faces, or tell render meshes from geometry: where Rhino stores them (inside the geometry chunk or in user data) has not been verified, so the report does not claim it.
- It does not explain why a file is large and gives no advice on what to delete or purge.
- It does not check the CRC of any chunk, so a damaged file can scan without a reported problem.
- It does not read archive versions before 50 (Rhino 4 and older); it stops with exit 2.
- It cannot see inside compressed chunks.
- It does not compare two files yet.

## Known limits

- **Layout read from files.** The object id and layer index (first 21 bytes of the attributes chunk) and the application id inside a user-data header are not described in the public openNURBS headers; they were read from files and checked against `rhino3dm` (object ids matched in a box corpus of 8,112 files written by rhino3dm). If a chunk is not laid out as expected the id shows as unknown rather than guessed.
- **Synthetic files only.** Only files written by rhino3dm and hand-built files were measured. Rhino may write chunks that are not in those files; they would show as `unknown chunk 0x...` rows, not as errors.
- **Linux only.** Windows and macOS are untested.
- **Large files.** The tool reads headers with seek and small reads and never loads the file, and a 6 GiB sparse test file with one huge record is scanned without reading it. Time grows with the number of records; files of 5 to 10 GB with hundreds of thousands of objects were not tested.
- Archive versions newer than 90 are scanned with a note and are unverified.

## Run the tests

```text
python -m pip install -e "./3dm-size[test]"
python -m pytest 3dm-size/tests
```

The fixtures in `tests/data` were written by `scripts/make_fixtures.py` (needs `pip install rhino3dm`; the tests themselves do not). They hold made-up content. See [PRIOR-ART.md](PRIOR-ART.md) for existing tools and where the format facts came from, and [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT. See [LICENSE](LICENSE).
