using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Serialization;

internal sealed class AtomicFiles(WorkspaceFiles workspace, string folder)
{
    private static readonly JsonSerializerOptions Options = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.CamelCase, AllowDuplicateProperties = false,
        UnmappedMemberHandling = JsonUnmappedMemberHandling.Disallow,
        RespectRequiredConstructorParameters = true
    };

    public FileStream Lock()
    {
        Directory.CreateDirectory(workspace.Resolve(folder));
        var elapsed = Stopwatch.StartNew();
        while (true)
        {
            try { return workspace.OpenLock(folder + "/writer.lock"); }
            catch (IOException e) when ((e.HResult & 0xFFFF) is 32 or 33 && elapsed.ElapsedMilliseconds < 5000)
            {
                Thread.Sleep(20);
            }
        }
    }

    public T Read<T>(string name, int maximum)
    {
        using var file = workspace.Open(folder + "/" + name, FileShare.Read | FileShare.Delete);
        if (file.Length > maximum) throw new InvalidDataException("Handoff file too large");
        return JsonSerializer.Deserialize<T>(file, Options) ?? throw new InvalidDataException("Missing record");
    }

    public IEnumerable<string> JsonNames() =>
        Directory.EnumerateFiles(workspace.Resolve(folder), "*.json").Select(path => Path.GetFileName(path));

    public void Write<T>(string name, T value, bool replace)
    {
        var target = workspace.Resolve(folder + "/" + name);
        var temp = workspace.Resolve(folder + "/" + Guid.NewGuid().ToString("N") + ".tmp");
        bool created = false;
        try
        {
            using (var file = new FileStream(temp, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                created = true;
                JsonSerializer.Serialize(file, value, Options);
                file.Flush(flushToDisk: true);
            }
#if HANDOFF_CRASH_TEST
            // Only a separate test build stops here. The test kills it from a different process.
            if (replace)
            {
                Console.Error.WriteLine("HEAD_STAGED");
                Thread.Sleep(Timeout.Infinite);
            }
#endif
            File.Move(temp, target, overwrite: replace);
            created = false;
        }
        finally { if (created) File.Delete(temp); }
    }
}
