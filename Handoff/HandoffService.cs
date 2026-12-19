using System.Text;
using System.Text.Json.Serialization;

internal record HandoffResult(string Status, string Selection, string InputStatus,
    string Version, string? Previous, string ManifestSha256, string Iteration, string Task,
    List<Difference> Differences, [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string? Brief);

internal sealed class HandoffService(WorkspaceFiles workspace, string folder,
    Func<WorkspaceFiles, IEnumerable<string>> sources)
{
    private readonly AtomicFiles files = new(workspace, folder);

    public (int Code, object Payload) Publish(string path, string expected, string? digest) =>
        Evaluate(path, expected, digest, publish: true);

    public (int Code, object Payload) Preview(string path, string expected) =>
        Evaluate(path, expected, null, publish: false);

    private (int Code, object Payload) Evaluate(string path, string expected, string? digest, bool publish)
    {
        string? prior = expected == "none" ? null : expected;
        if (prior != null) Head.ValidateId(prior);
        string relative = workspace.ManifestPath(path);
        using var stream = workspace.Open(relative);
        if (stream.Length > 1_048_576) throw new InvalidDataException("Manifest exceeds 1 MiB");
        byte[] manifest = new byte[stream.Length];
        stream.ReadExactly(manifest);
        if (digest != null)
        {
            Head.ValidateId(digest);
            string actual = Head.Digest(manifest);
            if (actual != digest)
                return (4, new { status = "CANDIDATE_CHANGED", expected = digest, actual });
        }
        var data = ResumeManifest.Read(new MemoryStream(manifest, writable: false));
        if (data.Inputs.Any(i => i.Path.StartsWith(folder + "/", StringComparison.OrdinalIgnoreCase)))
            throw new InvalidDataException("Manifest inputs must be outside the history store");

        using var writer = publish ? files.Lock() : null;
        var history = new History(files);
        Head? current;
        try { current = history.ReadHead(); }
        catch (DirectoryNotFoundException) when (!publish) { current = null; }
        var previous = current == null ? null : history.Find(current, current.Version);
        if (current?.Version != prior)
            return (4, new { status = "CONFLICT", expected, actual = current?.Version });

        var view = Resume.Check(workspace, data, sources);
        if (view.Brief == null) return (3, view);
        var head = Head.Create(manifest, prior);
        if (!publish)
        {
            if (prior == null && Directory.Exists(workspace.Resolve(folder))) history.CheckFirst(head);
            var delta = RevisionDelta.Compare(previous?.Verify(current!.Version), data);
            return (0, new { status = "PREVIEW", head.Version, head.Previous, head.ManifestSha256, delta });
        }
        history.Commit(new RevisionArchive(head, manifest, Encoding.UTF8.GetBytes(view.Brief)));
        return (0, new { status = "PUBLISHED", head.Version, head.Previous, head.ManifestSha256, data.Iteration, data.Task });
    }

    public (int Code, object Payload) Read(string? requested)
    {
        if (requested != null) Head.ValidateId(requested);
        var history = new History(files);
        var head = history.ReadHead();
        if (head == null) return (3, new { status = "NO_POINTER" });
        var item = history.Find(head, requested ?? head.Version);
        if (item == null) return (3, new { status = "NOT_PUBLISHED", requested });

        string selection = head.Version == item.Head.Version ? "CURRENT" : "HISTORICAL";
        var view = Resume.Check(workspace, item.Verify(item.Head.Version), sources);
        string status = view.Status == "CURRENT" ? selection : view.Status;
        return (view.Brief == null ? 3 : 0, new HandoffResult(status, selection, view.Status, item.Head.Version,
            item.Head.Previous, item.Head.ManifestSha256, view.Iteration, view.Task, view.Differences, view.Brief));
    }
}
