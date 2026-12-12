using System.IO;
using System.Text.Json;

namespace Limen.Handover;

internal sealed record HandoverFlag(string Severity, string Message);

internal sealed record HandoverReport(string ModelName, string Units, int ModelObjects,
    double? AbsoluteTolerance, double? Diagonal, IReadOnlyList<HandoverFlag> Flags)
{
    public static HandoverReport Read(Stream stream)
    {
        using var json = JsonDocument.Parse(stream);
        var root = json.RootElement;
        if (RequiredText(root, "tool") != "3dm-handover" ||
            !Version.TryParse(RequiredText(root, "schema_version"), out var version) ||
            version.Major != 1)
        {
            throw new InvalidDataException("Choose a 3dm-handover JSON report with schema version 1.x.");
        }

        var document = root.GetProperty("document");
        var inventory = root.GetProperty("inventory");
        var extents = root.GetProperty("extents");
        var flags = root.GetProperty("flags").EnumerateArray()
            .Select(flag => new HandoverFlag(RequiredText(flag, "severity"), RequiredText(flag, "message")))
            .ToArray();

        // A report can be opened on a different operating system from where it was written.
        string modelName = Path.GetFileName(RequiredText(root, "path").Replace('\\', '/'));
        int count = inventory.GetProperty("model_objects").GetInt32();
        if (count < 0)
            throw new InvalidDataException("The model object count must be nonnegative.");

        return new HandoverReport(modelName, RequiredText(document, "units"), count,
            OptionalNumber(document, "absolute_tolerance"), OptionalNumber(extents, "diagonal"), flags);
    }

    private static string RequiredText(JsonElement value, string name)
    {
        string? text = value.GetProperty(name).GetString();
        if (string.IsNullOrWhiteSpace(text))
            throw new InvalidDataException($"The report is missing a value for '{name}'.");
        return text;
    }

    private static double? OptionalNumber(JsonElement value, string name)
    {
        var property = value.GetProperty(name);
        if (property.ValueKind == JsonValueKind.Null)
            return null;

        double number = property.GetDouble();
        if (!double.IsFinite(number) || number < 0)
            throw new InvalidDataException($"The report contains an invalid value for '{name}'.");
        return number;
    }
}
