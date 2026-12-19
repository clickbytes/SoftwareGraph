using System.Security.Cryptography;

internal sealed record ReservationReply(string Status, Reservation? Reservation, string? Refusal = null);

internal sealed class ReservationService(WorkspaceFiles workspace, string task, TimeProvider clock)
{
    private readonly ReservationStore store = new(workspace, task);

    public ReservationReply Inspect()
    {
        var current = store.Read();
        return new(current?.Status(clock.GetUtcNow()) ?? "AVAILABLE", current);
    }

    public ReservationReply Reserve(string owner, long expected, long seconds, string[]? writeFiles = null)
    {
        Reservation.CheckOwner(owner);
        if (seconds is < 1 or > Reservation.MaximumSeconds)
            throw new InvalidDataException("Expected 1..86400 seconds");
        ReservationPaths.Validate(writeFiles);

        using var guard = store.Lock();
        var current = store.Read();
        var now = clock.GetUtcNow();
        var status = current?.Status(now) ?? "AVAILABLE";
        if ((current?.Version ?? 0) != expected)
            return new(status, current, "VERSION");
        if (status is not ("AVAILABLE" or "EXPIRED"))
            return new(status, current, "UNAVAILABLE");

        if (writeFiles is not null)
        {
            ReservationPaths.CheckWorkspace(workspace, writeFiles);
            var blockedUntil = ConflictDeadline(writeFiles);
            // Reading a large history can consume a short lease. Sample time
            // after this scan, still under the lock, and recheck our own state.
            now = clock.GetUtcNow();
            status = current?.Status(now) ?? "AVAILABLE";
            if (status is not ("AVAILABLE" or "EXPIRED"))
                return new(status, current, "UNAVAILABLE");
            if (now < blockedUntil)
                return new(status, current, "WRITE_CONFLICT");
        }

        var next = new Reservation(1, task, owner, checked(expected + 1), now, now.AddSeconds(seconds), null, null,
            writeFiles);
        store.Write(next, replace: current != null);
        return new("ACTIVE", next);
    }

    private DateTimeOffset ConflictDeadline(string[] writeFiles)
    {
        var requested = writeFiles.ToHashSet(ReservationPaths.Comparer);
        var deadline = DateTimeOffset.MinValue;
        foreach (var other in store.OtherReservations())
        {
            // A future start is CLOCK_ERROR and must also block a new writer.
            if (other.CompletedUtc is null && other.WriteFiles is not null &&
                other.ExpiresUtc > deadline && requested.Overlaps(other.WriteFiles))
                deadline = other.ExpiresUtc;
        }
        return deadline;
    }

    public ReservationReply Complete(string owner, long version, string evidence)
    {
        Reservation.CheckOwner(owner);
        if (version < 1) throw new InvalidDataException("Expected a positive version");
        using var stream = store.OpenEvidence(evidence);
        var hash = Convert.ToHexStringLower(SHA256.HashData(stream));

        // Decide under the same lock as takeover, after reading the evidence and waiting for the lock.
        using var guard = store.Lock();
        var current = store.Read();
        var now = clock.GetUtcNow();
        if (current == null) return new("AVAILABLE", null, "MISSING");
        var status = current.Status(now);
        if (current.Version != version) return new(status, current, "VERSION");
        if (current.Owner != owner) return new(status, current, "OWNER");
        if (status != "ACTIVE") return new(status, current, "UNAVAILABLE");

        var completed = current with { CompletedUtc = now, Sha256 = hash };
        store.Write(completed, replace: true);
        return new("COMPLETED", completed);
    }
}
