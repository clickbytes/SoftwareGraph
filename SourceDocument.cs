using System.Security.Cryptography;
using System.Text;

internal record Source(string Path, string Section, string Heading, object Item,
    int Start, int End, string Sha256, string Text);

internal record Line(int Start, int End, string Text);

internal sealed class SourceDocument(string path, byte[] bytes)
{
    public SourceDocument(string path) : this(path, File.ReadAllBytes(path)) { }

    public string Name { get; } = Path.GetFileName(path);
    private static readonly UTF8Encoding Utf8 = new(false, true);
    public string Snapshot => Hash(bytes);
    private static string Hash(ReadOnlySpan<byte> data) => Convert.ToHexStringLower(SHA256.HashData(data));

    public IEnumerable<Line> Lines()
    {
        int start = bytes.AsSpan().StartsWith(Encoding.UTF8.Preamble) ? 3 : 0;
        while (start < bytes.Length)
        {
            int lf = Array.IndexOf(bytes, (byte)'\n', start);
            int end = lf < 0 ? bytes.Length : lf;
            if (lf > start && bytes[lf - 1] == '\r') end--;
            yield return new Line(start, end, Utf8.GetString(bytes, start, end - start));
            if (lf < 0) yield break;
            start = lf + 1;
        }
    }

    public string Digest(Line line) => Hash(bytes.AsSpan(line.Start, line.End - line.Start));

    public Source Anchor(Line line, string section, string heading, object item) =>
        new(Name, section, heading, item, line.Start, line.End, Digest(line), line.Text);
}
