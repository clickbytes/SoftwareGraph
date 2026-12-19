using System.Diagnostics;

internal static class GitBlob
{
    public static byte[] Read(string repository, string oid)
    {
        if (oid.Length is not (40 or 64) || !oid.All(char.IsAsciiHexDigit))
            throw new InvalidDataException("A full Git object ID is required");

        var start = new ProcessStartInfo("git")
        {
            ArgumentList = { "--no-replace-objects", "-C", repository, "cat-file", "blob", oid },
            UseShellExecute = false,
            RedirectStandardOutput = true,
            CreateNoWindow = true
        };
        start.Environment["GIT_NO_LAZY_FETCH"] = "1";
        using var git = StartGit(start);
        using var bytes = new MemoryStream();
        git.StandardOutput.BaseStream.CopyTo(bytes);
        git.WaitForExit();
        if (git.ExitCode != 0) throw new IOException($"Git blob unavailable: {oid}");
        return bytes.ToArray();
    }

    private static Process StartGit(ProcessStartInfo start)
    {
        try
        {
            return Process.Start(start) ?? throw new IOException("Unable to start Git");
        }
        catch (System.ComponentModel.Win32Exception error)
        {
            throw new IOException("Unable to start Git. Check the git executable on PATH.", error);
        }
    }
}
