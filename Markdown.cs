using System.Text.RegularExpressions;

internal static class Markdown
{
    public static IEnumerable<Line> OutsideFences(IEnumerable<Line> lines)
    {
        string? fence = null;
        foreach (var line in lines)
        {
            var marker = Regex.Match(line.Text, @"^ {0,3}(`{3,}|~{3,})(.*)$");
            if (!marker.Success)
            {
                if (fence is null) yield return line;
                continue;
            }

            var run = marker.Groups[1].Value;
            var rest = marker.Groups[2].Value;
            if (fence is null)
            {
                if (run[0] == '`' && rest.Contains('`')) yield return line;
                else fence = run;
            }
            else if (run[0] == fence[0] && run.Length >= fence.Length && rest.Trim(' ', '\t').Length == 0)
                fence = null;
        }
    }
}
