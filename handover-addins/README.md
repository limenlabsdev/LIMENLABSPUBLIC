# Rhino and Revit handover add-ins

Export a handover report from Rhino, then review it from Revit before importing the model. The add-ins use the existing [`3dm-handover`](../inspect3dm/README.md#3dm-handover-new-in-030) JSON format. You can also generate the same report from a terminal with `3dm-handover model.3dm --json`.

These are early Windows builds from source. The Rhino project targets Rhino 8 in .NET Core mode. The Revit project targets Revit 2025 and 2026 and builds against the selected installation. Both commands work offline. The Rhino command reads the saved `.3dm` and writes a new report. The Revit command reads the report without opening the `.3dm` or modifying the current document.

## Build and load Rhino

Run these commands in PowerShell from the repository root with the .NET 8 SDK, Rhino 8, and Python 3.10 or later installed.

```powershell
py -m venv .handover-venv
.\.handover-venv\Scripts\python.exe -m pip install ./inspect3dm
$env:LIMEN_3DM_HANDOVER_EXE = (Resolve-Path .\.handover-venv\Scripts\3dm-handover.exe).Path
dotnet build handover-addins/Rhino -c Release
& "$env:ProgramW6432\Rhino 8\System\Rhino.exe"
```

Close any running Rhino windows before starting Rhino from this shell so the plug-in can read the configured executable path. To keep the setting across sessions, add `LIMEN_3DM_HANDOVER_EXE` to your Windows user environment with that same full path. For a custom Rhino installation, pass `-p:RhinoSystemDir="C:\path\to\Rhino 8\System"` to the build.

1. In Rhino, use `PluginManager` to install `handover-addins\Rhino\bin\Release\net7.0-windows\Limen.Handover.Rhino.rhp` from the checkout.
2. Save the model and run `LimenExportHandover`. The export reads the last version saved to disk. Save your changes first and wait for the command history to report that the export finished before editing the file again.
3. Pick a new `.handover.json` filename. The command keeps reports that contain errors or warnings. For a large model, the export has a three-minute timeout.

## Build and load Revit

Run this from the repository root on a Windows machine with the .NET 8 SDK and Revit installed. Build separately for each Revit version you use.

```powershell
dotnet build handover-addins/Revit -c Release -p:RevitVersion=2026
```

For Revit 2025, pass `-p:RevitVersion=2025`. For a custom installation, also pass `-p:RevitInstallDir="C:\path\to\Revit"`.

1. Copy [Limen.Handover.Revit.addin](Revit/Limen.Handover.Revit.addin) into `%APPDATA%\Autodesk\Revit\Addins\2026` (or `2025` for Revit 2025). Create the directory if needed.
2. Edit the manifest's `Assembly` element to use the full path to `handover-addins\Revit\bin\Release\Revit2026\net8.0-windows\Limen.Handover.Revit.dll` from your checkout. Use the matching version in the path and escape any ampersands as `&amp;`.
3. Restart Revit and open a project. On the **Add-Ins** tab, choose **External Tools → Review Rhino Handover** and select the report. Expand the details for flag messages.

The summary shows units, the number of model objects, absolute tolerance, and the bounding-box diagonal. For the full object inventory, extents, and all flags, open the JSON. For geometry validity and short-curve checks, run `3dm-inspect --profile revit`. The report includes the source file path and may include model author metadata. Review it before sending it to someone else.

## Verification

Run the report contract checks with `dotnet run --project handover-addins/Checks`. These checks require .NET 8 and neither host application.

For a host smoke test, export a saved Rhino model with units and a closed box, open the JSON in Revit, and compare the summary with `3dm-handover --json`. Repeat with model units set to **None** and verify that the exported report includes the units flag. Cancel each file picker and check that nothing was written or changed. Select invalid JSON in Revit and verify that the add-in reports an error.

## License

MIT. See the repository [LICENSE](../LICENSE).
