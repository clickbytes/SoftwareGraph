using System.Text;
using System.Text.Json;

internal static class SourceContext
{
    // SG00 selects offsets. Only the original document supplies excerpt text.
    public static string Render(SourceDocument document, Dictionary<string, JsonElement> graph, int budget)
    {
        if (budget is <= 0 or > 6000)
            throw new ArgumentException("Expected 1..6000 bytes");

        var offsets = graph.Values.Where(record => record.GetProperty("kind").GetString() != "TestCase")
            .Select(record => record.GetProperty("source").GetProperty("start").GetInt32())
            .ToHashSet();
        var stage = StartImporter.Read(document).Single(record => record.Id == "AL/gate/R00");
        if (!graph.ContainsKey(stage.Id) || stage.Items.Any(source => !offsets.Contains(source.Start)))
            throw new InvalidDataException("Incomplete R00 sources");
        var output = new StringBuilder($"{document.Name} · SHA-256 {document.Snapshot}\n")
            .Append("Wyciąg §13/R00 i powiązanych fragmentów. Zakresy bajtów UTF-8 [start,end).\n")
            .Append("Pominięto pozostały tekst dokumentu. Pakiet nie zawiera raportów wykonania AL.\n");

        var lines = Markdown.OutsideFences(document.Lines()).ToArray();
        foreach (var (prefix, extra) in Sections())
        {
            int index = Array.FindIndex(lines, line => line.Text.StartsWith(prefix, StringComparison.Ordinal));
            if (index < 0) throw new InvalidDataException($"Missing heading: {prefix}");
            var heading = lines[index];
            var section = lines.Skip(index + 1).TakeWhile(line => !line.Text.StartsWith('#'))
                .Where(line => line.Text.Length != 0).ToArray();
            var selected = section.Where(line => offsets.Contains(line.Start)).Concat(extra(section))
                .Distinct().OrderBy(line => line.Start).ToArray();
            if (selected.Length == 0) throw new InvalidDataException($"Missing sources: {prefix}");
            output.Append('\n').Append(heading.Text).Append('\n');
            foreach (var line in selected)
                output.Append($"[{line.Start},{line.End}) ").Append(line.Text).Append('\n');
        }

        string result = output.ToString();
        int required = Encoding.UTF8.GetByteCount(result);
        if (required > budget) throw new InvalidDataException($"Insufficient budget: {budget}, need {required} UTF-8 bytes");
        return result;
    }

    private static IEnumerable<(string Prefix, Func<Line[], IEnumerable<Line>> Extra)> Sections()
    {
        yield return ("### R00 ", _ => []);
        yield return ("### 14.2. ", _ => []);
        yield return ("### 2.2. ", _ => []);
        yield return ("### 8.3. ", lines => lines.Take(1));
        yield return ("### 14.3. ", lines => lines.Take(1));
        yield return ("### 16.4. ", lines => lines.Take(2));
    }
}
