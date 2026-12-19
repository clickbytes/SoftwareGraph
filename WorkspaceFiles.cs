using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using Microsoft.Win32.SafeHandles;

internal sealed class WorkspaceFiles
{
    private readonly string root;

    public WorkspaceFiles(string directory)
    {
        root = Path.GetFullPath(directory);
        if (!Directory.Exists(root)) throw new DirectoryNotFoundException(root);
        for (var dir = new DirectoryInfo(root); dir != null; dir = dir.Parent)
            RejectLink(dir.FullName);
    }

    public static void Validate(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || path.Contains('\\') || path.Contains(':')
            || Path.IsPathRooted(path)) throw new InvalidDataException("Expected relative POSIX path");
        foreach (var part in path.Split('/'))
            if (string.IsNullOrWhiteSpace(part) || part.EndsWith('.') || part.EndsWith(' ')
                || part.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0
                || Regex.IsMatch(part, @"^(CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[0-9¹²³]|LPT[0-9¹²³]) *(?:\.|$)",
                    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant))
                throw new InvalidDataException("Invalid path component");
    }

    public string ManifestPath(string path)
    {
        var relative = Path.GetRelativePath(root, Path.GetFullPath(path)).Replace(Path.DirectorySeparatorChar, '/');
        Validate(relative);
        return relative;
    }

    public string Resolve(string path)
    {
        Validate(path);
        string current = root;
        foreach (var part in path.Split('/'))
        {
            current = Path.Combine(current, part);
            try { RejectLink(current); }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
        }
        return current;
    }

    private static void RejectLink(string path)
    {
        if (File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint))
            throw new InvalidDataException($"Links are not accepted: {path}");
    }

    public FileStream Open(string path, FileShare sharing = FileShare.Read)
    {
        return SingleLink(new FileStream(Resolve(path), FileMode.Open, FileAccess.Read, sharing), path);
    }

    public FileStream OpenLock(string path) =>
        SingleLink(new FileStream(Resolve(path), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None), path);

    private static FileStream SingleLink(FileStream stream, string path)
    {
        if (OperatingSystem.IsWindows() && (!GetFileInformationByHandleEx(stream.SafeFileHandle, 1, out var info,
                Marshal.SizeOf<StandardInfo>()) || info.Links != 1))
        {
            stream.Dispose();
            throw new InvalidDataException($"Cannot confirm a single file link: {path}");
        }
        return stream;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct StandardInfo
    {
        public long AllocationSize, EndOfFile;
        public uint Links;
        public byte DeletePending, Directory;
    }

    [DllImport("kernel32.dll")]
    private static extern bool GetFileInformationByHandleEx(SafeFileHandle file, int infoClass,
        out StandardInfo info, int size);
}
