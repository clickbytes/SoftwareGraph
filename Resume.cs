using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

internal record ResumeInput(string Path, string Sha256);
internal record Difference(string Path, string Reason);
internal record ResumeView(string Status, string Iteration, string Task, List<Difference> Differences,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Brief);

internal record ResumeManifest(int Schema, string Iteration, string Task, string Note, ResumeInput[] Inputs,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] SourceScope[]? Watch = null,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Spec = null)
{
    public static ResumeManifest Read(Stream stream)
    {
        if (stream.Length > 1_048_576) throw new InvalidDataException("Manifest exceeds 1 MiB");
        var manifest = JsonSerializer.Deserialize<ResumeManifest>(stream, new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase, AllowDuplicateProperties = false,
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
        });
        if (manifest is not { Schema: 1 or 2, Inputs.Length: > 0 }
            || !Regex.IsMatch(manifest.Iteration ?? "", @"\AIT-[0-9]{4}[A-Z]?\z")
            || !Regex.IsMatch(manifest.Task ?? "", @"\A[A-Za-z0-9][A-Za-z0-9_.-]*/task/[A-Za-z0-9][A-Za-z0-9_.-]*\z"))
            throw new InvalidDataException("Invalid resume manifest");
        if (manifest.Schema == 2)
        {
            SourceScope.Validate(manifest.Watch);
            if (string.IsNullOrWhiteSpace(manifest.Spec) || manifest.Spec == manifest.Note ||
                !manifest.Inputs.Any(i => i?.Path == manifest.Spec))
                throw new InvalidDataException("Missing scope input");
        }
        else if (manifest.Watch != null || manifest.Spec != null) throw new InvalidDataException("Scope requires schema 2");
        WorkspaceFiles.Validate(manifest.Note);
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var entry in manifest.Inputs)
        {
            if (entry?.Sha256 is not { Length: 64 } || !entry.Sha256.All(c => char.IsAsciiHexDigitLower(c)))
                throw new InvalidDataException("Invalid SHA-256");
            WorkspaceFiles.Validate(entry.Path);
            if (!paths.Add(entry.Path)) throw new InvalidDataException($"Duplicate path: {entry.Path}");
        }
        if (!manifest.Inputs.Any(e => e.Path == "START.MD") || !manifest.Inputs.Any(e => e.Path == manifest.Note))
            throw new InvalidDataException("START.MD and note must be included");
        if (manifest.Watch != null)
            foreach (var scope in manifest.Watch)
                if (!paths.Any(scope.Includes))
                    throw new InvalidDataException($"No inputs declared for {scope.Folder}");
        return manifest;
    }
}

internal static class Resume
{
    public static ResumeView Check(WorkspaceFiles files, string path, Func<WorkspaceFiles, IEnumerable<string>> sources)
    {
        using var stream = files.Open(files.ManifestPath(path));
        return Check(files, ResumeManifest.Read(stream), sources);
    }

    public static ResumeView Check(WorkspaceFiles files, ResumeManifest manifest,
        Func<WorkspaceFiles, IEnumerable<string>> sources)
    {
        List<Difference> differences = [];
        byte[]? note = null;
        foreach (var input in manifest.Inputs)
        {
            try
            {
                using var file = files.Open(input.Path);
                byte[] hash;
                if (input.Path == manifest.Note)
                {
                    if (file.Length > 262_144) throw new InvalidDataException("Brief exceeds 256 KiB");
                    note = new byte[file.Length];
                    file.ReadExactly(note);
                    hash = SHA256.HashData(note);
                }
                else if (input.Path == manifest.Spec)
                {
                    if (file.Length > 262144) throw new InvalidDataException("Scope exceeds 256 KiB");
                    var spec = new byte[file.Length];
                    file.ReadExactly(spec);
                    hash = SHA256.HashData(spec);
                    if (Convert.ToHexStringLower(hash) == input.Sha256) Snapshot.VerifyScope(manifest, spec);
                }
                else hash = SHA256.HashData(file);
                if (Convert.ToHexStringLower(hash) != input.Sha256)
                    differences.Add(new(input.Path, "changed"));
            }
            catch (Exception ex) when (ex is FileNotFoundException or DirectoryNotFoundException)
            {
                differences.Add(new(input.Path, "missing"));
            }
        }

        var known = manifest.Inputs.Select(i => i.Path).ToHashSet(StringComparer.Ordinal);
        var discover = manifest.Watch == null ? sources(files) :
            manifest.Watch.SelectMany(scope => scope.ListFiles(files, requireMatch: false));
        foreach (var relative in discover)
            if (known.Add(relative)) differences.Add(new(relative, "added"));
        string status = differences.Any(d => d.Reason == "missing") ? "MISSING" :
            differences.Count > 0 ? "STALE" : "CURRENT";
        if (status == "CURRENT" && manifest.Schema == 2) Snapshot.ValidateNote(note!);
        return new(status, manifest.Iteration, manifest.Task, differences,
            status == "CURRENT" ? new UTF8Encoding(false, true).GetString(note!) : null);
    }
}
