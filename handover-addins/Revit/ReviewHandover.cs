using System.IO;
using System.Globalization;
using System.Text.Json;
using Autodesk.Revit.Attributes;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using RevitDialog = Autodesk.Revit.UI.TaskDialog;
using WinForms = System.Windows.Forms;

namespace Limen.Handover.RevitAddin;

[Autodesk.Revit.Attributes.Transaction(TransactionMode.ReadOnly)]
public sealed class ReviewHandover : IExternalCommand
{
    public Result Execute(ExternalCommandData commandData, ref string message, ElementSet elements)
    {
        using var dialog = new WinForms.OpenFileDialog
        {
            Title = "Open a 3dm-handover report",
            Filter = "Handover report (*.json)|*.json",
        };
        if (dialog.ShowDialog(new MainWindow(commandData.Application.MainWindowHandle))
            != WinForms.DialogResult.OK)
            return Result.Cancelled;

        HandoverReport report;
        try
        {
            using var stream = File.OpenRead(dialog.FileName);
            if (stream.Length > 4 * 1024 * 1024)
                throw new InvalidDataException("The selected report exceeds 4 MiB.");
            report = HandoverReport.Read(stream);
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException or
            JsonException or InvalidOperationException or KeyNotFoundException or FormatException)
        {
            message = $"Could not open the handover report. {ex.Message}";
            return Result.Failed;
        }

        var task = new RevitDialog("Rhino Handover")
        {
            MainInstruction = report.ModelName,
            MainContent = $"Units: {report.Units}\n"
                + $"Model objects: {report.ModelObjects:N0}\n"
                + $"Absolute tolerance: {Length(report.AbsoluteTolerance, report.Units)}\n"
                + $"Bounding-box diagonal: {Length(report.Diagonal, report.Units)}\n"
                + $"Reported flags: {report.Flags.Count:N0}",
            FooterText = "Preflight of the saved Rhino file. Run the Revit import to check the import result.",
        };
        if (report.Flags.Count > 0)
        {
            const int displayedFlags = 15;
            task.ExpandedContent = string.Join("\n", report.Flags.Take(displayedFlags)
                .Select(flag => $"{flag.Severity}: {flag.Message}"));
            if (report.Flags.Count > displayedFlags)
                task.ExpandedContent += $"\nSee the JSON for the remaining {report.Flags.Count - displayedFlags} flags.";
        }
        task.Show();
        return Result.Succeeded;
    }

    private static string Length(double? value, string units) =>
        value is { } length && units is not ("none" or "unset")
            ? $"{length.ToString("G6", CultureInfo.CurrentCulture)} {units}"
            : "Unavailable";

    private sealed class MainWindow(IntPtr handle) : WinForms.IWin32Window
    {
        public IntPtr Handle { get; } = handle;
    }
}
