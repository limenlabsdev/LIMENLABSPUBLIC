using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text.Json;
using Rhino;
using Rhino.Commands;
using Rhino.PlugIns;
using WinForms = System.Windows.Forms;

[assembly: Guid("A951BB07-AB38-4DC8-A5F9-F92EA3FB4CDC")]

namespace Limen.Handover.RhinoAddin;

public sealed class HandoverPlugIn : PlugIn { }

public sealed class ExportHandover : Command
{
    public override string EnglishName => "LimenExportHandover";

    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        string source = doc.Path;
        if (string.IsNullOrEmpty(source) || !File.Exists(source) ||
            !string.Equals(Path.GetExtension(source), ".3dm", StringComparison.OrdinalIgnoreCase))
        {
            RhinoApp.WriteLine("Save the Rhino model as a .3dm file before exporting a handover report.");
            return Result.Failure;
        }

        string? executable = Environment.GetEnvironmentVariable("LIMEN_3DM_HANDOVER_EXE");
        if (string.IsNullOrWhiteSpace(executable) || !Path.IsPathFullyQualified(executable) ||
            !string.Equals(Path.GetExtension(executable), ".exe", StringComparison.OrdinalIgnoreCase) ||
            !File.Exists(executable))
        {
            RhinoApp.WriteLine("Set LIMEN_3DM_HANDOVER_EXE to the full path of 3dm-handover.exe, then restart Rhino.");
            return Result.Failure;
        }

        using var dialog = new WinForms.SaveFileDialog
        {
            Title = "Export handover report from the saved Rhino file",
            Filter = "Handover report (*.json)|*.json",
            DefaultExt = "json",
            OverwritePrompt = false,
            FileName = Path.GetFileNameWithoutExtension(source) + ".handover.json",
            InitialDirectory = Path.GetDirectoryName(source),
        };
        if (dialog.ShowDialog() != WinForms.DialogResult.OK)
            return Result.Cancel;

        string output = dialog.FileName;
        if (!string.Equals(Path.GetExtension(output), ".json", StringComparison.OrdinalIgnoreCase))
        {
            RhinoApp.WriteLine("Choose a report filename with the .json extension.");
            return Result.Failure;
        }

        if (File.Exists(output))
        {
            RhinoApp.WriteLine("Choose a new report filename. That file already exists.");
            return Result.Failure;
        }

        // File.Move also checks the destination in case another export finishes first.
        RhinoApp.WriteLine($"Reading saved model '{Path.GetFileName(source)}' in the background.");
        _ = ExportAndNotifyAsync(executable, source, output);
        return Result.Success;
    }

    private static async Task ExportAndNotifyAsync(string executable, string source, string output)
    {
        string message;
        try
        {
            var report = await Task.Run(() => ExportAsync(executable, source, output)).ConfigureAwait(false);
            message = $"Wrote {output} ({report.Flags.Count} handover flags).";
        }
        catch (Exception ex) when (ex is IOException or InvalidDataException or UnauthorizedAccessException
            or System.ComponentModel.Win32Exception or JsonException or TimeoutException
            or InvalidOperationException or KeyNotFoundException or FormatException)
        {
            message = $"Handover export failed. {ex.Message}";
        }
        RhinoApp.InvokeOnUiThread(new Action(() => RhinoApp.WriteLine(message)));
    }

    private static async Task<HandoverReport> ExportAsync(string executable, string source, string output)
    {
        var startInfo = new ProcessStartInfo(executable)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
        };
        startInfo.ArgumentList.Add(source);
        startInfo.ArgumentList.Add("--json");
        startInfo.Environment["PYTHONIOENCODING"] = "utf-8";

        string temporary = Path.Combine(Path.GetDirectoryName(output)!, $".handover-{Guid.NewGuid():N}.tmp");
        try
        {
            HandoverReport report;
            using (var file = new FileStream(temporary, FileMode.CreateNew, FileAccess.ReadWrite, FileShare.None))
            using (var process = Process.Start(startInfo) ?? throw new IOException("Could not start 3dm-handover."))
            using (var timeout = new CancellationTokenSource(TimeSpan.FromMinutes(3)))
            {
                var stderr = process.StandardError.ReadToEndAsync();
                try
                {
                    await process.StandardOutput.BaseStream.CopyToAsync(file, timeout.Token).ConfigureAwait(false);
                    await process.WaitForExitAsync(timeout.Token).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    throw new TimeoutException("3dm-handover exceeded the three-minute timeout.");
                }
                finally
                {
                    if (!process.HasExited)
                        process.Kill(entireProcessTree: true);
                }

                string error = (await stderr.ConfigureAwait(false)).Trim();
                // Exit 1 means a report was produced and contains findings at the selected threshold.
                if (process.ExitCode is not (0 or 1))
                    throw new IOException(error.Length == 0 ? $"3dm-handover exited with code {process.ExitCode}." : error);

                file.Position = 0;
                report = HandoverReport.Read(file);
            }

            File.Move(temporary, output);
            return report;
        }
        finally
        {
            File.Delete(temporary);
        }
    }
}
