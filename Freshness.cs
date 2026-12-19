internal record Revision(string Snapshot, string? CriterionSha256, string? ReportSha256, string? CodeSha256);

internal record Freshness(string Status, string Criterion, string Report, Revision? Historical, Revision Current,
    string[] Differences)
{
    public static Freshness Compare(string criterion, string report, Revision? historical, Revision current)
    {
        if (historical == null)
            return new("NO_HISTORY", criterion, report, null, current, ["history"]);

        List<string> changes = [];
        if (historical.CriterionSha256 != current.CriterionSha256) changes.Add("criterion");
        if (historical.ReportSha256 != current.ReportSha256) changes.Add("report");
        if (historical.CodeSha256 != current.CodeSha256) changes.Add("code");
        string state = current.ReportSha256 == null || current.CodeSha256 == null ? "MISSING" :
            changes.Count != 0 ? "STALE" : "CURRENT";
        return new(state, criterion, report, historical, current, [.. changes]);
    }
}
