using System.Diagnostics;
using System.Text;

internal record CliResult(int ExitCode, string Output, string Error);
internal sealed class OutputLimitException : Exception;

internal sealed class CliProcess(string program, string? entry)
{
    public async Task<CliResult> Run(params string[] args)
    {
        var start = new ProcessStartInfo(program)
        {
            UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = new UTF8Encoding(false, true),
            StandardErrorEncoding = Encoding.UTF8
        };
        if (entry != null) start.ArgumentList.Add(entry);
        foreach (var arg in args) start.ArgumentList.Add(arg);

        using var process = Process.Start(start) ?? throw new IOException("Unable to start CLI");
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(2));
        var stdout = Drain(process.StandardOutput, 2_000_000, timeout.Token);
        var stderr = Drain(process.StandardError, 16_384, timeout.Token);
        try
        {
            await Task.WhenAll(process.WaitForExitAsync(timeout.Token), stdout, stderr).WaitAsync(timeout.Token);
            return new CliResult(process.ExitCode, await stdout ?? throw new OutputLimitException(),
                await stderr ?? throw new OutputLimitException());
        }
        catch (OperationCanceledException)
        {
            if (!process.HasExited)
            {
                process.Kill(entireProcessTree: true);
                process.WaitForExit(500);
            }
            throw new TimeoutException();
        }
    }

    // Keep draining both pipes if a limit is exceeded so that the child cannot block on writes.
    private static async Task<string?> Drain(StreamReader stream, int limit, CancellationToken token)
    {
        var text = new StringBuilder();
        var buffer = new char[4096];
        bool exceeded = false;
        int count;
        while ((count = await stream.ReadAsync(buffer.AsMemory(), token)) != 0)
        {
            if (text.Length + count > limit) exceeded = true;
            if (!exceeded) text.Append(buffer, 0, count);
        }
        return exceeded ? null : text.ToString();
    }
}
