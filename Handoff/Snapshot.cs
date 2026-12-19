using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

internal sealed record SnapshotSpec(int Schema, string Iteration, string Task, string Note,
    string[] Include, SourceScope[] Watch);

internal static class Snapshot
{
    internal static ResumeManifest Create(WorkspaceFiles workspace, string path)
    {
        string relative = workspace.ManifestPath(path);
        using var stream = workspace.Open(relative);
        if (stream.Length > 262144) throw new InvalidDataException("Scope exceeds 256 KiB");
        byte[] raw = new byte[stream.Length];
        stream.ReadExactly(raw);
        var spec = Read(raw);
        var names = ExplicitInputs(relative, spec);
        foreach (var watch in spec.Watch)
            foreach (var name in watch.ListFiles(workspace, requireMatch: true))
            {
                if (!names.Add(name)) throw new InvalidDataException($"Ambiguous scope for {name}");
                if (names.Count > 8192) throw new InvalidDataException("Too many inputs");
            }

        ResumeInput Capture(string name)
        {
            if (name == relative) return new(name, Head.Digest(raw));
            using var input = workspace.Open(name);
            if (name == spec.Note)
            {
                if (input.Length > 262144) throw new InvalidDataException("Brief exceeds 256 KiB");
                byte[] bytes = new byte[input.Length];
                input.ReadExactly(bytes);
                ValidateNote(bytes);
                return new(name, Head.Digest(bytes));
            }
            return new(name, Convert.ToHexStringLower(SHA256.HashData(input)));
        }
        var inputs = names.Order(StringComparer.Ordinal).Select(Capture).ToArray();
        var candidate = new ResumeManifest(2, spec.Iteration, spec.Task, spec.Note, inputs, spec.Watch, relative);
        var serialized = JsonSerializer.SerializeToUtf8Bytes(candidate, new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase, WriteIndented = true
        });
        if (serialized.Length > 1048574) throw new InvalidDataException("Manifest exceeds 1 MiB");
        return ResumeManifest.Read(new MemoryStream(serialized));
    }

    internal static void ValidateNote(byte[] bytes)
    {
        if (string.IsNullOrWhiteSpace(new UTF8Encoding(false, true).GetString(bytes).TrimStart('\uFEFF')))
            throw new InvalidDataException("Expected a non-empty brief");
    }

    private static SnapshotSpec Read(byte[] raw)
    {
        var spec = JsonSerializer.Deserialize<SnapshotSpec>(raw, new JsonSerializerOptions
        {
            PropertyNamingPolicy = JsonNamingPolicy.CamelCase, AllowDuplicateProperties = false,
            UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow
        });
        if (spec is not { Schema: 1, Include: not null })
            throw new InvalidDataException("Expected scope schema 1");
        SourceScope.Validate(spec.Watch);

        return spec;
    }

    private static HashSet<string> ExplicitInputs(string relative, SnapshotSpec spec)
    {
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        void Include(string name)
        {
            WorkspaceFiles.Validate(name);
            if (!names.Add(name)) throw new InvalidDataException($"Ambiguous scope for {name}");
            if (names.Count > 8192) throw new InvalidDataException("Too many inputs");
        }
        Include(relative);
        Include("START.MD");
        Include(spec.Note);
        foreach (var name in spec.Include) Include(name);
        return names;
    }

    internal static void VerifyScope(ResumeManifest manifest, byte[] raw)
    {
        var spec = Read(raw);
        if (spec.Task != manifest.Task || spec.Iteration != manifest.Iteration || spec.Note != manifest.Note ||
            spec.Watch.Length != manifest.Watch!.Length || spec.Watch.Zip(manifest.Watch).Any(pair =>
                pair.First.Folder != pair.Second.Folder ||
                pair.First.Recursive != pair.Second.Recursive ||
                !pair.First.Extensions.SequenceEqual(pair.Second.Extensions, StringComparer.Ordinal)))
            throw new InvalidDataException("Declared scope does not match the captured specification");

        var required = ExplicitInputs(manifest.Spec!, spec);
        var paths = manifest.Inputs.Select(i => i.Path).ToHashSet(StringComparer.Ordinal);
        foreach (var name in required)
            if (!paths.Contains(name)) throw new InvalidDataException($"Missing explicit input {name}");
        foreach (var path in paths)
        {
            int owners = spec.Watch.Count(scope => scope.Includes(path)) + (required.Contains(path) ? 1 : 0);
            if (owners != 1)
                throw new InvalidDataException($"Ambiguous or undeclared input {path}");
        }
    }
}
