internal sealed class History(AtomicFiles files)
{
    private const string Pointer = "current.json";

    public Head? ReadHead()
    {
        try
        {
            var head = files.Read<Head>(Pointer, 1024);
            head.Validate();
            return head;
        }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
    }

    private RevisionArchive Load(string version)
    {
        Head.ValidateId(version);
        var archive = files.Read<RevisionArchive>(version + ".json", 2_000_000);
        archive.Verify(version);
        return archive;
    }

    // Only the pointer and its predecessor chain establish publication.
    public RevisionArchive? Find(Head head, string version)
    {
        RevisionArchive? found = null;
        string? id = head.Version;
        var seen = new HashSet<string>();
        while (id != null)
        {
            if (!seen.Add(id)) throw new InvalidDataException("Cyclic revision history");
            var item = Load(id);
            if (id == head.Version && item.Head != head)
                throw new InvalidDataException("Pointer does not match archive");
            if (version == id) found = item;
            id = item.Head.Previous;
        }
        return found;
    }

    public void CheckFirst(Head head)
    {
        // A missing pointer must not silently start a second chain in an existing store.
        // Retrying precisely the same interrupted first publication is safe.
        if (head.Previous == null && files.JsonNames().Any(name => name != head.Version + ".json"))
            throw new InvalidDataException("Missing pointer in a non-empty history store");
    }

    public void Commit(RevisionArchive archive)
    {
        string id = archive.Head.Version;
        archive.Verify(id);
        CheckFirst(archive.Head);
        try
        {
            // A previous interrupted writer may already have stored identical bytes.
            var existing = Load(id);
            if (existing.Head != archive.Head || !existing.Manifest.SequenceEqual(archive.Manifest)
                || !existing.Note.SequenceEqual(archive.Note))
                throw new InvalidDataException("Conflicting immutable archive");
        }
        catch (FileNotFoundException)
        {
            files.Write(id + ".json", archive, replace: false);
        }
        files.Write(Pointer, archive.Head, replace: true);
    }
}
