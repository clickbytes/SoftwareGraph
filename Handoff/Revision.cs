using System.Security.Cryptography;
using System.Text;
using System.Text.Json.Serialization;

internal record Head(string Version, string ManifestSha256, [property: JsonRequired] string? Previous)
{
    public static string Digest(byte[] bytes) => Convert.ToHexStringLower(SHA256.HashData(bytes));

    public static void ValidateId(string id)
    {
        if (id is not { Length: 64 } || !id.All(char.IsAsciiHexDigitLower))
            throw new InvalidDataException("Expected lowercase SHA-256");
    }

    public static Head Create(byte[] manifest, string? previous)
    {
        var digest = Digest(manifest);
        var bytes = Encoding.ASCII.GetBytes($"SG04/1\n{digest}\n{previous ?? "none"}\n");
        return new Head(Digest(bytes), digest, previous);
    }

    public void Validate()
    {
        ValidateId(Version);
        ValidateId(ManifestSha256);
        if (Previous != null) ValidateId(Previous);
    }
}

internal record RevisionArchive(Head Head, byte[] Manifest, byte[] Note)
{
    public ResumeManifest Verify(string version)
    {
        if (Head is null || Manifest is null || Note is null || Note.Length > 262_144)
            throw new InvalidDataException("Invalid archive");
        Head.Validate();
        if (version != Head.Version || Head != Head.Create(Manifest, Head.Previous))
            throw new InvalidDataException("Inconsistent revision digest");

        using var stream = new MemoryStream(Manifest, writable: false);
        var inputs = ResumeManifest.Read(stream);
        if (inputs.Inputs.Single(i => i.Path == inputs.Note).Sha256 != Head.Digest(Note))
            throw new InvalidDataException("Corrupted archived note");
        return inputs;
    }
}
