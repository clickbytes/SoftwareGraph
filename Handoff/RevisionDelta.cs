internal sealed record ScopeLabel(string Iteration, string Task, int Schema, string Note, string? Spec)
{
    internal static ScopeLabel From(ResumeManifest manifest) =>
        new(manifest.Iteration, manifest.Task, manifest.Schema, manifest.Note, manifest.Spec);
}

internal sealed record RevisionDelta(ScopeLabel? Before, ScopeLabel After, bool WatchChanged,
    string[] Added, string[] RemovedFromScope, string[] Changed, int Unchanged)
{
    internal static RevisionDelta Compare(ResumeManifest? before, ResumeManifest after)
    {
        static string[] Sorted(IEnumerable<string> names) => names.Order(StringComparer.Ordinal).ToArray();
        var prior = (before?.Inputs ?? []).ToDictionary(i => i.Path, i => i.Sha256, StringComparer.Ordinal);
        var next = after.Inputs.ToDictionary(i => i.Path, i => i.Sha256, StringComparer.Ordinal);
        var added = Sorted(next.Keys.Except(prior.Keys, StringComparer.Ordinal));
        var removed = Sorted(prior.Keys.Except(next.Keys, StringComparer.Ordinal));
        var changed = Sorted(next.Keys.Where(k => prior.TryGetValue(k, out string? hash) && next[k] != hash));

        return new(before == null ? null : ScopeLabel.From(before), ScopeLabel.From(after),
            before?.Schema != after.Schema || !Rules(before?.Watch).SequenceEqual(Rules(after.Watch)),
            added, removed, changed, next.Count - added.Length - changed.Length);
    }

    private static IEnumerable<(string, string)> Rules(SourceScope[]? watch) =>
        (watch ?? []).OrderBy(w => w.Folder, StringComparer.Ordinal)
            .SelectMany(w => w.Extensions.Select(e => e.ToLowerInvariant()).Order(StringComparer.Ordinal)
                .Select(ext => (w.Folder, ext)));
}
