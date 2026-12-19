using System.Text.Json;

internal static class ReferenceCheck
{
    public static Dictionary<string, JsonElement> Validate(SourceDocument document, JsonElement root)
    {
        if (root.GetProperty("schema").GetString() != "SG00/1")
            throw new InvalidDataException("Expected SG00/1 annotations");
        if (root.GetProperty("snapshot").GetString() != document.Snapshot)
            throw new InvalidDataException("Snapshot mismatch");

        var lines = document.Lines().ToDictionary(line => line.Start);
        var definitions = StartImporter.Read(document).ToArray();
        var byId = definitions.ToDictionary(entry => entry.Id);
        var byStart = definitions.SelectMany(entry => entry.Items).ToDictionary(item => item.Start);
        var records = new Dictionary<string, JsonElement>();
        foreach (var record in root.GetProperty("records").EnumerateArray())
        {
            var id = Required(record, "id");
            if (!records.TryAdd(id, record)) throw new InvalidDataException($"Duplicate ID: {id}");
            var source = record.GetProperty("source");
            if (!lines.TryGetValue(source.GetProperty("start").GetInt32(), out var line)
                || line.End != source.GetProperty("end").GetInt32()
                || line.Text != Required(source, "text")
                || document.Name != Required(source, "path")
                || document.Digest(line) != Required(source, "sha256"))
                throw new InvalidDataException($"Source mismatch: {id}");
            if (record.GetProperty("evidence").GetArrayLength() != 0)
                throw new InvalidDataException($"Unexpected evidence: {id}");
            var kind = Required(record, "kind");
            if (kind is "Task" or "Milestone" or "AcceptanceCriterion")
            {
                var anchor = kind == "Task" ? byStart.GetValueOrDefault(line.Start) : byId.GetValueOrDefault(id)?.Source;
                if (anchor is null || anchor.Start != line.Start
                    || (kind != "Task" && byId[id].Kind != kind)
                    || anchor.Heading != Required(source, "heading")
                    || anchor.Section != Required(source, "section")
                    || !JsonElement.DeepEquals(source.GetProperty("item"), JsonSerializer.SerializeToElement(anchor.Item)))
                    throw new InvalidDataException($"Annotation mismatch: {id}");
            }
        }
        if (records.Count == 0) throw new InvalidDataException("No records");
        foreach (var (id, record) in records)
        {
            switch (Required(record, "kind"))
            {
                case "Task" or "Milestone":
                    CheckTargets(records, id, "depends_on", "Task", "Dependency");
                    CheckTargets(records, id, "requires", "AcceptanceCriterion");
                    break;
                case "TestCase":
                    CheckTarget(records, id, "for_task", Required(record, "for_task"), ["Task"]);
                    CheckTargets(records, id, "verifies", "AcceptanceCriterion");
                    break;
                case "Dependency" or "AcceptanceCriterion":
                    break;
                default:
                    throw new InvalidDataException($"Unknown kind: {id}");
            }
        }
        return records;
    }

    private static string Required(JsonElement element, string key) =>
        element.GetProperty(key).GetString() is { Length: > 0 } value ? value
            : throw new InvalidDataException($"Empty {key}");

    private static void CheckTargets(Dictionary<string, JsonElement> records, string id,
        string relation, params string[] allowed)
    {
        var seen = new HashSet<string>();
        foreach (var item in records[id].GetProperty(relation).EnumerateArray())
        {
            var target = item.GetString() ?? "";
            if (!seen.Add(target)) throw new InvalidDataException($"Duplicate: {id} {relation} {target}");
            CheckTarget(records, id, relation, target, allowed);
        }
    }

    private static void CheckTarget(Dictionary<string, JsonElement> records, string id,
        string relation, string target, string[] allowed)
    {
        if (!records.TryGetValue(target, out var record))
            throw new InvalidDataException($"Missing target: {id} {relation} {target}");
        if (!allowed.Contains(Required(record, "kind")))
            throw new InvalidDataException($"Wrong kind: {id} {relation} {target}");
    }
}
