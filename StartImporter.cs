using System.Text.RegularExpressions;

internal record Definition(string Id, string Kind, Source Source, List<Source> Items)
{
    public string[] Evidence => [];
}

internal static class StartImporter
{
    public static IEnumerable<Definition> Read(SourceDocument document)
    {
        var records = ReadStages(document).Concat(ReadCriteria(document));
        var ids = new HashSet<string>();
        foreach (var record in records)
        {
            if (!ids.Add(record.Id)) throw new InvalidDataException($"Duplicate ID: {record.Id}");
            yield return record;
        }
    }

    private static IEnumerable<Line> Section(SourceDocument document, string prefix)
    {
        int depth = prefix.IndexOf(' ');
        bool started = false;
        foreach (var line in Markdown.OutsideFences(document.Lines()))
        {
            if (!started)
            {
                if (!line.Text.StartsWith(prefix, StringComparison.Ordinal)) continue;
                started = true;
            }
            else if (line.Text.StartsWith('#') && Regex.Match(line.Text, @"^(#+) ") is { Success: true } heading
                     && heading.Groups[1].Length <= depth)
                yield break;
            yield return line;
        }
    }

    private static IEnumerable<Definition> ReadStages(SourceDocument document)
    {
        var pending = new HashSet<string>();
        string? stage = null;
        string heading = "";
        List<Source> items = [];
        bool found = false;

        foreach (var line in Section(document, "## 13. "))
        {
            string text = line.Text;
            if (Regex.Match(text, @"^\| (R[0-9]{2}) \|") is { Success: true } summary)
            {
                if (!pending.Add(summary.Groups[1].Value))
                    throw new InvalidDataException($"Duplicate summary: {summary.Groups[1].Value}");
            }
            if (Regex.Match(text, @"^### (R[0-9]{2}) ") is { Success: true } match)
            {
                if (stage != null) throw new InvalidDataException($"Missing exit: {stage}");
                heading = text;
                stage = match.Groups[1].Value;
                pending.Remove(stage);
                items = [];
                continue;
            }

            if (stage != null)
            {
                if (Regex.Match(text, @"^([0-9]+)\. ") is { Success: true } number)
                {
                    var value = number.Groups[1].Value;
                    if (!int.TryParse(value, out int item) || item != items.Count + 1)
                        throw new InvalidDataException($"Unexpected item: {stage}/{value}");
                    items.Add(document.Anchor(line, $"13/{stage}", heading, item));
                }
                else if (text.StartsWith("**Exit gate:** "))
                {
                    if (items.Count == 0) throw new InvalidDataException($"Missing items: {stage}");
                    var exit = document.Anchor(line, $"13/{stage}", heading, "exit");
                    found = true;
                    yield return new Definition($"AL/gate/{stage}", "Milestone", exit, items);
                    stage = null;
                }
            }
        }
        if (stage != null) throw new InvalidDataException($"Missing exit: {stage}");
        if (pending.Count != 0) throw new InvalidDataException($"Missing stage: {pending.First()}");
        if (!found) throw new InvalidDataException("Missing stages in section 13");
    }

    private static IEnumerable<Definition> ReadCriteria(SourceDocument document)
    {
        using var section = Section(document, "### 14.2. ").GetEnumerator();
        if (!section.MoveNext()) throw new InvalidDataException("Missing section 14.2");
        string heading = section.Current.Text;
        bool found = false;
        while (section.MoveNext())
        {
            var line = section.Current;
            string text = line.Text;
            if (!text.StartsWith('|') || text.StartsWith("| ID |") || text.StartsWith("|---"))
                continue;
            var row = Regex.Match(text, @"^\|\s*([A-Z]+-[0-9]{2})\s*\|.+\|.+\| *$");
            if (!row.Success) throw new InvalidDataException($"Invalid criterion at byte {line.Start}");
            var code = row.Groups[1].Value;
            var id = $"AL/criterion/{code}";
            found = true;
            yield return new Definition(id, "AcceptanceCriterion", document.Anchor(line, "14.2", heading, code), []);
        }
        if (!found) throw new InvalidDataException("Missing criteria in section 14.2");
    }
}
