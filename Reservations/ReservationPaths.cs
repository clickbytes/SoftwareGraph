internal static class ReservationPaths
{
    internal static readonly StringComparer Comparer = StringComparer.OrdinalIgnoreCase;
    internal const int MaximumRecordBytes = 64 * 1024;

    internal static void Validate(string[]? paths)
    {
        if (paths is null) return;
        if (paths.Length is < 1 or > 32)
            throw new InvalidDataException("Expected 1..32 declared write files");

        var seen = new HashSet<string>(Comparer);
        foreach (var path in paths)
        {
            if (path is null || path.Length > 256)
                throw new InvalidDataException("Invalid declared write file length");
            WorkspaceFiles.Validate(path);
            foreach (var part in path.Split('/'))
            {
                if (part.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('.' or '-' or '_' or ' ')) ||
                    Comparer.Equals(part, ".git") || Comparer.Equals(part, ".sg-reservations") ||
                    Comparer.Equals(part, "bin") || Comparer.Equals(part, "obj"))
                    throw new InvalidDataException("Invalid declared write file component");
            }
            if (!seen.Add(path))
                throw new InvalidDataException("Duplicate declared write file");
        }
    }

    internal static void CheckWorkspace(WorkspaceFiles workspace, IEnumerable<string> paths)
    {
        foreach (var path in paths)
        {
            var parts = path.Split('/');
            string relative = "";
            for (int i = 0; i < parts.Length; i++)
            {
                var part = parts[i];
                relative += i == 0 ? part : "/" + part;
                var resolved = workspace.Resolve(relative);
                bool leaf = i == parts.Length - 1;
                FileAttributes attributes;
                try { attributes = File.GetAttributes(resolved); }
                catch (FileNotFoundException) when (leaf) { continue; }

                // Require a listed name, including for any live parent. A Windows alternate
                // name for a real entry must not produce another reservation identity.
                var parent = Path.GetDirectoryName(resolved)!;
                if (!Directory.EnumerateFileSystemEntries(parent).Any(entry =>
                        Comparer.Equals(Path.GetFileName(entry), part)))
                    throw new InvalidDataException("Alternate path names are not accepted");

                bool isDirectory = attributes.HasFlag(FileAttributes.Directory);
                if (leaf == isDirectory)
                    throw new InvalidDataException("Expected a file under existing directories");
                if (leaf)
                {
                    using var file = workspace.Open(relative);
                }
            }
        }
    }
}
