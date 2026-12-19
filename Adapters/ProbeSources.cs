internal static class ProbeSources
{
    public static IEnumerable<string> Enumerate(WorkspaceFiles files)
    {
        const string folder = "spikes/AL.PtyProbe";
        var probe = files.Resolve(folder);
        if (!Directory.Exists(probe)) yield break;
        foreach (var source in Directory.EnumerateFiles(probe).Order(StringComparer.Ordinal))
        {
            var ext = Path.GetExtension(source);
            if (ext.Equals(".cs", StringComparison.OrdinalIgnoreCase) ||
                ext.Equals(".csproj", StringComparison.OrdinalIgnoreCase))
                yield return folder + "/" + Path.GetFileName(source);
        }
    }
}
