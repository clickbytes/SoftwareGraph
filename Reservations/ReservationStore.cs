using System.Security.Cryptography;
using System.Text;

internal sealed class ReservationStore
{
    private const string Folder = ".sg-reservations";
    private readonly WorkspaceFiles workspace;
    private readonly AtomicFiles files;
    private readonly string task;
    private readonly string name;

    public ReservationStore(WorkspaceFiles workspace, string task)
    {
        Reservation.CheckTask(task);
        this.workspace = workspace;
        this.task = task;
        files = new AtomicFiles(workspace, Folder);
        name = FileName(task);
    }

    public FileStream Lock() => files.Lock();

    public FileStream OpenEvidence(string path)
    {
        if (path.StartsWith(Folder + "/", StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("Evidence must be outside the reservation store");
        return workspace.Open(path);
    }

    public Reservation? Read()
    {
        try
        {
            var record = files.Read<Reservation>(name, ReservationPaths.MaximumRecordBytes);
            record.Validate(task);
            return record;
        }
        catch (FileNotFoundException) { return null; }
        catch (DirectoryNotFoundException) { return null; }
    }

    // Called while the writer lock is held, so every accepted scope uses one decision point.
    public IEnumerable<Reservation> OtherReservations()
    {
        foreach (var candidate in files.JsonNames())
        {
            if (candidate == name) continue;
            var record = files.Read<Reservation>(candidate, ReservationPaths.MaximumRecordBytes);
            Reservation.CheckTask(record.Task);
            if (candidate != FileName(record.Task))
                throw new InvalidDataException("Reservation file does not match its task");
            record.Validate(record.Task);
            yield return record;
        }
    }

    private static string FileName(string task) =>
        Convert.ToHexStringLower(SHA256.HashData(Encoding.UTF8.GetBytes(task))) + ".json";

    public void Write(Reservation record, bool replace)
    {
        record.Validate(task);
        files.Write(name, record, replace);
    }
}
