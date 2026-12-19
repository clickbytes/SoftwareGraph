using System.Text.Json;
using System.Security.Cryptography;
using System.Text;

internal record Call(string Operation, int? ExitCode, string Stderr, string? OutputSha256);

internal sealed class CodeGraphReader(CliProcess cli, string root) : IImpactReader
{
    private sealed class Stop(string status) : Exception(status);
    public List<Call> Calls { get; } = [];

    public async Task<Impact> Read(string symbol, string expectedIndex)
    {
        if (string.IsNullOrWhiteSpace(symbol) || symbol.StartsWith('-'))
            throw new ArgumentException("Expected a symbol name");
        try
        {
            await CheckIndex(expectedIndex);
            var results = await Fetch("query", symbol, "--json", "--limit", "10", "--path", root);
            var matches = results.EnumerateArray().Select(r => r.GetProperty("node"))
                .Where(n => Text(n, "name") == symbol).ToArray();
            if (matches.Length > 1) return new("AMBIGUOUS");
            var result = matches.Length == 0 ? new Impact("EMPTY") : await ReadImpact(matches[0]);
            await CheckIndex(expectedIndex);
            return result;
        }
        catch (Stop stop) { return new(stop.Message); }
        catch (TimeoutException) { return new("TIMEOUT"); }
        catch (OutputLimitException) { return new("TRUNCATED"); }
        catch (Exception e) when (e is IOException or System.ComponentModel.Win32Exception)
        { return new("TOOL_ERROR"); }
        catch (Exception e) when (e is JsonException or InvalidOperationException or KeyNotFoundException
                                  or FormatException or ArgumentException)
        { return new("INVALID_RESPONSE"); }
    }

    private async Task<JsonElement> Fetch(string operation, params string[] args)
    {
        CliResult result;
        try { result = await cli.Run([operation, ..args]); }
        catch
        {
            Calls.Add(new(operation, null, "", null));
            throw;
        }
        var digest = Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(result.Output)));
        Calls.Add(new(operation, result.ExitCode, result.Error, digest));
        if (result.ExitCode != 0)
            throw new Stop(result.Error.Contains("unknown command", StringComparison.OrdinalIgnoreCase)
                || result.Error.Contains("unknown option", StringComparison.OrdinalIgnoreCase)
                ? "UNSUPPORTED" : "TOOL_ERROR");
        if (!string.IsNullOrWhiteSpace(result.Error))
            throw new Stop(result.Error.Contains("truncated", StringComparison.OrdinalIgnoreCase)
                ? "TRUNCATED" : "PARTIAL");
        return JsonSerializer.Deserialize<JsonElement>(result.Output, new JsonSerializerOptions
        {
            AllowDuplicateProperties = false
        });
    }

    private async Task CheckIndex(string expected)
    {
        var status = await Fetch("status", root, "--json");
        if (!status.GetProperty("initialized").GetBoolean()) throw new Stop("NO_INDEX");
        if (Text(status, "version") != "1.6.7") throw new Stop("UNSUPPORTED");
        if (!Path.GetFullPath(Text(status, "projectPath")).Equals(root, OperatingSystem.IsWindows()
                ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal)
            || status.GetProperty("worktreeMismatch").ValueKind != JsonValueKind.Null
            || status.GetProperty("lastIndexed").GetString() != expected
            || !DateTimeOffset.TryParse(expected, out _))
            throw new Stop("STALE");
        var changes = status.GetProperty("pendingChanges");
        if (new[] { "added", "modified", "removed" }.Any(k => changes.GetProperty(k).GetInt32() != 0))
            throw new Stop("STALE");
        var index = status.GetProperty("index");
        if (status.GetProperty("rebuildInProgress").GetBoolean()
            || status.GetProperty("unparsedLanguages").GetArrayLength() > 0
            || index.GetProperty("state").GetString() != "complete"
            || index.GetProperty("pendingRefs").GetInt32() != 0
            || index.GetProperty("reindexRecommended").GetBoolean()
            || new[] { "filesNeedingReindex", "filesWithParseErrors", "filesOverSizeLimit" }
                .Any(k => index.GetProperty(k).GetInt32() != 0))
            throw new Stop("PARTIAL");
    }

    private async Task<Impact> ReadImpact(JsonElement node)
    {
        var source = LocationOf(node);
        var report = await Fetch("impact", source.Name, "--json", "--file", source.FilePath, "--path", root);
        if (Text(report, "file") != source.FilePath) return new("STALE");
        // CodeGraph echoes --file even if it had to return definitions from other files.
        if (report.GetProperty("filteredOut").GetBoolean()) return new("PARTIAL");
        if (report.TryGetProperty("truncated", out var flag) && flag.GetBoolean()) return new("TRUNCATED");
        if (report.TryGetProperty("changedOnDisk", out var delta) && delta.GetArrayLength() > 0) return new("STALE");
        var targets = report.GetProperty("targets");
        if (report.GetProperty("ambiguous").GetBoolean() || targets.GetArrayLength() != 1)
            return new("AMBIGUOUS");
        if (Text(targets[0], "id") != Text(node, "id") || LocationOf(targets[0]) != source
            || Text(report, "symbol") != source.Name) return new("STALE");
        var affected = report.GetProperty("affected").EnumerateArray().Select(LocationOf).ToArray();
        if (report.GetProperty("nodeCount").GetInt32() != affected.Length) return new("PARTIAL");
        return new("MATCH", source, affected, Text(node, "id"));
    }

    private static Location LocationOf(JsonElement node)
    {
        var file = Text(node, "filePath");
        var line = node.GetProperty("startLine").GetInt32();
        if (line < 1 || file.StartsWith('-') || Path.IsPathRooted(file) || file.Split('/', '\\').Contains(".."))
            throw new JsonException();
        return new(Text(node, "name"), Text(node, "kind"), file, line);
    }

    private static string Text(JsonElement node, string key) =>
        node.GetProperty(key).GetString() is { Length: > 0 } value ? value : throw new JsonException();
}
