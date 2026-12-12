using System.Text;
using System.Text.Json;
using Limen.Handover;

// A subset of the JSON emitted by 3dm-handover --json for an unset-units model.
const string source = """
    {
      "tool": "3dm-handover",
      "tool_version": "0.3.0",
      "schema_version": "1.0",
      "path": "C:\\Projects\\Hôtel\\model.3dm",
      "document": {"units": "none", "absolute_tolerance": 0.01},
      "inventory": {"model_objects": 0},
      "extents": {"diagonal": null},
      "flags": [{"severity": "error", "id": "units_unset", "message": "The model has no units."}]
    }
    """;

var report = Parse(source);
if (report.ModelName != "model.3dm" || report.Units != "none" || report.ModelObjects != 0 ||
    report.AbsoluteTolerance != 0.01 || report.Diagonal is not null ||
    report.Flags.Single() != new HandoverFlag("error", "The model has no units."))
    throw new Exception("The 3dm-handover fields did not survive parsing.");

if (Parse(source.Replace("\"1.0\"", "\"1.1\"")).ModelName != "model.3dm")
    throw new Exception("An additive schema version was rejected.");

Reject<InvalidDataException>(source.Replace("\"1.0\"", "\"2.0\""));
Reject<InvalidDataException>(source.Replace("\"3dm-handover\"", "\"3dm-inspect\""));
Reject<JsonException>("{");
Console.WriteLine("Handover report checks passed.");

static HandoverReport Parse(string json)
{
    using var input = new MemoryStream(Encoding.UTF8.GetBytes(json));
    return HandoverReport.Read(input);
}

static void Reject<T>(string json) where T : Exception
{
    try
    {
        Parse(json);
    }
    catch (T)
    {
        return;
    }
    throw new Exception($"Expected {typeof(T).Name}.");
}
