using System.Security.Cryptography;
using System.Text.Json;

internal record ContainmentInputs(string ProbeSha256, string? CommandSha256, string Started,
    string Os, string Runtime, string Architecture, string Pwsh);

internal static class ContainmentAdapter
{
    private record Report(int SchemaVersion, string Status, string ProbeSha256,
        string Started, string Os, string Runtime, string Architecture, string Pwsh, Attempt? Positive, Attempt? Negative);

    private record Attempt(string Status, string CommandSha256, long? ElapsedMs,
        bool? AssignmentSucceeded, int? AssignmentError, bool? Resumed, bool? MarkerCreated,
        bool? RootMemberBeforeResume, bool? ChildMember, uint? RootExitCode, uint? ChildExitCode,
        bool? MarkerBeforeResume, uint? PreviousSuspendCount, uint? RootPid, string? RootCreatedFileTime,
        uint? ChildPid, string? ChildReportedFileTime, string? ChildCreatedFileTime,
        bool? WorkAcknowledged, string? Failure,
        uint? ActiveBeforeResume, uint? ActiveWithChild, uint? ActiveAfter);

    public const string CriterionId = "AL/criterion/GOV-02";

    public static Evidence<ContainmentInputs> Check(SourceDocument source, string? path) =>
        CheckBytes(source, path, path == null ? null : File.ReadAllBytes(path));

    public static Evidence<ContainmentInputs> CheckBytes(SourceDocument source, string? path, byte[]? bytes)
    {
        var definition = StartImporter.Read(source).Single(record => record.Id == CriterionId);
        Report? report = bytes == null ? null : JsonSerializer.Deserialize<Report>(bytes, new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase,
            AllowDuplicateProperties = false
        }) ?? throw new InvalidDataException("Empty report");

        ContainmentInputs? inputs = null;
        if (report != null)
        {
            if (report.SchemaVersion != 1 || !ValidDigest(report.ProbeSha256)
                || !DateTimeOffset.TryParse(report.Started, out _) || string.IsNullOrWhiteSpace(report.Os)
                || string.IsNullOrWhiteSpace(report.Runtime) || string.IsNullOrWhiteSpace(report.Architecture) || string.IsNullOrWhiteSpace(report.Pwsh))
                throw new InvalidDataException("Missing or invalid containment metadata");
            inputs = new(report.ProbeSha256, report.Positive?.CommandSha256 ?? report.Negative?.CommandSha256,
                report.Started, report.Os, report.Runtime, report.Architecture, report.Pwsh);
        }

        var positive = Evaluate(report?.Positive, false);
        var negative = Evaluate(report?.Negative, true, positive.Status == "PASS", report?.Positive?.CommandSha256);
        if (positive.Status == "PASS" && negative.Status == "PASS" && report?.Status != "PASS")
            throw new InvalidDataException("Inconsistent report status");

        return new(source.Snapshot, CriterionId, definition.Source.Sha256, Path.GetFileName(path),
            bytes == null ? null : Convert.ToHexStringLower(SHA256.HashData(bytes)), inputs, [positive, negative]);
    }

    private static bool ValidDigest(string? hash) => hash is { Length: 64 } && hash.All(char.IsAsciiHexDigit);

    private static bool ValidTime(string? value) => long.TryParse(value, out var time) && time > 0;

    private static Trial Evaluate(Attempt? trial, bool denied, bool controlPassed = false, string? command = null)
    {
        var name = denied ? "negative" : "positive";
        string expected = denied
            ? "AssignProcessToJobObject denied (5), no resume or marker, root stopped (80)"
            : "Root assigned before resume, marker and child observed, both stopped (79)";
        if (trial is null) return new(name, expected, "NOT RUN", null, []);

        List<string> problems = [];
        if (trial.Status != "PASS" || trial.Failure != null || trial.ElapsedMs is not >= 0)
            problems.Add("Incomplete or failed run");
        if (!ValidDigest(trial.CommandSha256) || (denied && trial.CommandSha256 != command))
            problems.Add("Missing or different command");
        if (trial.RootPid is not > 0 || !ValidTime(trial.RootCreatedFileTime) || trial.MarkerBeforeResume != false)
            problems.Add("Missing root identity or marker already present");
        if (trial.AssignmentSucceeded != !denied || trial.AssignmentError != (denied ? 5 : 0))
            problems.Add("Unexpected assignment result");
        if (trial.RootMemberBeforeResume != !denied || trial.ActiveBeforeResume != (denied ? 0u : 1u))
            problems.Add("Unexpected membership before resume");
        if (trial.Resumed != !denied || trial.MarkerCreated != !denied)
            problems.Add("Unexpected resume or marker");
        if (trial.RootExitCode != (denied ? 80u : 79u) || trial.ActiveAfter != 0)
            problems.Add("Root cleanup not confirmed");

        if (denied)
        {
            if (!controlPassed) problems.Add("Missing valid positive control");
            if (trial.PreviousSuspendCount != null || trial.ChildMember != null || trial.ChildPid != null
                || trial.ChildReportedFileTime != null || trial.ChildCreatedFileTime != null
                || trial.ActiveWithChild != null || trial.ChildExitCode != null || trial.WorkAcknowledged != null)
                problems.Add("Unexpected resume or child observation");
        }
        else if (trial.PreviousSuspendCount != 1 || trial.ChildPid is not > 0 || trial.ChildPid == trial.RootPid
                 || !ValidTime(trial.ChildCreatedFileTime) || trial.ChildCreatedFileTime != trial.ChildReportedFileTime
                 || trial.WorkAcknowledged != true
                 || trial.ChildMember != true || trial.ActiveWithChild != 2 || trial.ChildExitCode != 79)
            problems.Add("Unconfirmed resume, child identity, membership or cleanup");

        return new(name, expected, problems.Count == 0 ? "PASS" : "FAIL", trial.ElapsedMs, [.. problems]);
    }
}
