using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

internal sealed record SourceScope(string Folder, string[] Extensions,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingDefault)] bool Recursive = false)
{
    internal static void Validate(SourceScope[]? scopes)
    {
        if (scopes is not { Length: > 0 and <= 256 })
            throw new InvalidDataException("Expected 1 to 256 source folders");
        var folders = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var scope in scopes)
        {
            if (scope?.Extensions is not { Length: > 0 and <= 64 })
                throw new InvalidDataException("Expected 1 to 64 extensions per folder");
            WorkspaceFiles.Validate(scope.Folder);
            if (!folders.Add(scope.Folder)) throw new InvalidDataException("Duplicate folder");
            var suffixes = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            foreach (var suffix in scope.Extensions)
                if (suffix == null || !Regex.IsMatch(suffix, @"\A\.[a-zA-Z0-9][a-zA-Z0-9_+-]{0,30}\z")
                    || !suffixes.Add(suffix))
                    throw new InvalidDataException("Invalid or duplicate file extension");
        }
    }

    private static bool Generated(string name) =>
        name.Equals("bin", StringComparison.OrdinalIgnoreCase) ||
        name.Equals("obj", StringComparison.OrdinalIgnoreCase);

    // Reuse the same predicate when validating a captured manifest against its spec.
    internal bool Includes(string relative)
    {
        if (!relative.StartsWith(Folder + "/", StringComparison.Ordinal) ||
            !Extensions.Contains(Path.GetExtension(relative), StringComparer.OrdinalIgnoreCase))
            return false;
        string file = relative[(Folder.Length + 1)..];
        int slash = file.LastIndexOf('/');
        return slash < 0 || (Recursive && !file[..slash].Split('/').Any(Generated));
    }

    internal IEnumerable<string> ListFiles(WorkspaceFiles workspace, bool requireMatch)
    {
        var pending = new Stack<string>();
        pending.Push(Folder);
        bool found = false;
        while (pending.TryPop(out var folder))
        {
            string directory = workspace.Resolve(folder);
            string[] entries;
            try { entries = Directory.GetFileSystemEntries(directory); }
            catch (DirectoryNotFoundException) when (!requireMatch) { continue; }
            foreach (var entry in entries.Order(StringComparer.Ordinal))
            {
                string name = Path.GetFileName(entry);
                string relative = folder + "/" + name;
                if (Directory.Exists(entry))
                {
                    if (Recursive && !Generated(name))
                        pending.Push(relative); // Resolve checks each component before enumeration.
                    continue;
                }
                if (!Includes(relative)) continue;
                workspace.Resolve(relative);
                found = true;
                yield return relative;
            }
        }
        if (!found && requireMatch) throw new InvalidDataException($"No matching inputs in {Folder}");
    }
}
