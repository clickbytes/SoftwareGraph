internal record Location(string Name, string Kind, string FilePath, int StartLine);
internal record Impact(string Status, Location? Symbol = null, Location[]? Affected = null, string? LocalNodeId = null);

internal interface IImpactReader
{
    Task<Impact> Read(string symbol, string expectedIndex);
}

internal static class CodeSuggestions
{
    public static async Task<object> ForTask(WorkItem task, IImpactReader reader, string symbol, string expected)
    {
        var impact = await reader.Read(symbol, expected);
        var tests = impact.Status == "MATCH" && impact.Affected != null
            ? impact.Affected.Where(IsTestCandidate).Distinct().ToArray() : [];
        return new { task.Id, task.Criteria, symbol, expectedIndex = expected, impact, suggestedTests = tests };
    }

    private static bool IsTestCandidate(Location location)
    {
        string path = location.FilePath.Replace('\\', '/');
        return path.StartsWith("tests/", StringComparison.OrdinalIgnoreCase)
            || path.Contains("/tests/", StringComparison.OrdinalIgnoreCase)
            || path.EndsWith("Tests.cs", StringComparison.OrdinalIgnoreCase);
    }
}
