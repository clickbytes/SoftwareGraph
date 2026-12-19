using System.Text.Json.Serialization;

internal record Trial(string Name, string Expected, string Status, long? ElapsedMs, string[] Problems);

internal record Evidence<T>(string Snapshot, string Criterion, string CriterionSha256,
    string? Report, string? ReportSha256, T? Inputs, Trial[] Trials)
{
    [JsonIgnore]
    public int ExitCode => Trials.Any(t => t.Status == "FAIL") ? 1 :
        Trials.Length > 0 && Trials.All(t => t.Status == "PASS") ? 0 : 3;
}
