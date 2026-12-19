using System.Security.Cryptography;
using System.Text.Json;

internal static class ContainmentHistory
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase, AllowDuplicateProperties = false
    };

    public static Freshness Compare(SourceDocument source, string historyPath, string reportPath, string binaryPath)
    {
        const string id = ContainmentAdapter.CriterionId;
        string name = Path.GetFileName(reportPath);
        var criterion = StartImporter.Read(source).SingleOrDefault(record => record.Id == id);
        var bytes = File.Exists(reportPath) ? File.ReadAllBytes(reportPath) : null;
        var current = new Revision(source.Snapshot, criterion?.Source.Sha256,
            bytes == null ? null : Convert.ToHexStringLower(SHA256.HashData(bytes)), HashFile(binaryPath));
        var entry = Load(historyPath, id, name);
        if (entry == null) return Freshness.Compare(id, name, null, current);

        var historical = new Revision(entry.Snapshot, entry.CriterionSha256,
            entry.ReportSha256, entry.Inputs?.ProbeSha256?.ToLowerInvariant());
        var comparison = Freshness.Compare(id, name, historical, current);
        if (comparison.Status != "CURRENT") return comparison;

        // Re-evaluate the exact bytes that were hashed. No test process is launched.
        var observed = ContainmentAdapter.CheckBytes(source, reportPath, bytes);
        if (observed.ExitCode != 0 || !Equals(entry.Inputs, observed.Inputs)
            || !JsonElement.DeepEquals(JsonSerializer.SerializeToElement(entry.Trials),
                                       JsonSerializer.SerializeToElement(observed.Trials)))
            return comparison with { Status = "UNCONFIRMED", Differences = ["observations"] };
        return comparison;
    }

    private static Evidence<ContainmentInputs>? Load(string path, string id, string name)
    {
        if (!File.Exists(path)) return null;
        var history = JsonSerializer.Deserialize<Evidence<ContainmentInputs>[]>(File.ReadAllBytes(path), Options);
        var entry = history?.SingleOrDefault(run => run?.Criterion == id && run.Report == name);
        if (entry == null || entry.Trials is not { Length: > 0 } || entry.Inputs == null) return null;
        foreach (var digest in new[] { entry.Snapshot, entry.CriterionSha256, entry.ReportSha256, entry.Inputs.ProbeSha256 })
            if (digest is not { Length: 64 } || !digest.All(char.IsAsciiHexDigit))
                throw new InvalidDataException("Invalid historical digest");
        return entry;
    }

    private static string? HashFile(string path)
    {
        if (!File.Exists(path)) return null;
        using var stream = File.OpenRead(path);
        return Convert.ToHexStringLower(SHA256.HashData(stream));
    }
}
