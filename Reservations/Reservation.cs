using System.Text.RegularExpressions;
using System.Text.Json.Serialization;

internal sealed record Reservation(int Schema, string Task, string Owner, long Version,
    DateTimeOffset StartedUtc, DateTimeOffset ExpiresUtc, DateTimeOffset? CompletedUtc, string? Sha256,
    [property: JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)] string[]? WriteFiles = null)
{
    internal const int MaximumSeconds = 86400;

    public static void CheckTask(string task)
    {
        if (!Regex.IsMatch(task, @"\AAL/task/[A-Za-z0-9][A-Za-z0-9._-]{0,127}\z"))
            throw new InvalidDataException("Expected AL/task/ID");
    }

    public static void CheckOwner(string? owner)
    {
        if (owner is null || !Regex.IsMatch(owner, @"\A[A-Za-z0-9][A-Za-z0-9._-]{0,63}\z"))
            throw new InvalidDataException("Invalid owner");
    }

    public void Validate(string task)
    {
        CheckOwner(Owner);
        ReservationPaths.Validate(WriteFiles);
        var duration = ExpiresUtc - StartedUtc;
        if (Schema != 1 || Task != task || Version <= 0 || StartedUtc.Offset != TimeSpan.Zero
            || ExpiresUtc.Offset != TimeSpan.Zero || duration <= TimeSpan.Zero
            || duration > TimeSpan.FromSeconds(MaximumSeconds) || duration.Ticks % TimeSpan.TicksPerSecond != 0
            || (CompletedUtc is null) != (Sha256 is null)
            || CompletedUtc is { } time && (time.Offset != TimeSpan.Zero || time < StartedUtc || time >= ExpiresUtc)
            || Sha256 is not null && !Regex.IsMatch(Sha256, @"\A[0-9a-f]{64}\z"))
            throw new InvalidDataException("Invalid reservation");
    }

    public string Status(DateTimeOffset now) =>
        CompletedUtc.HasValue ? "COMPLETED" : now < StartedUtc ? "CLOCK_ERROR" :
        now >= ExpiresUtc ? "EXPIRED" : "ACTIVE";
}
