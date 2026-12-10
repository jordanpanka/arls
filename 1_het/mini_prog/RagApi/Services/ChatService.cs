using System.Net.Http.Json;
using System.Text.Json;
using ef;
using Microsoft.AspNetCore.Mvc;
using Microsoft.EntityFrameworkCore;
public class ChatService
{
    private readonly CodeDbContext db;
    private readonly HttpClient httpClient;
    private readonly IConfiguration configuration;
    public ChatService(CodeDbContext cdb, HttpClient client, IConfiguration conf)
    {
        db = cdb;
        httpClient = client;
        configuration = conf;
    }
    public async Task<ServiceResult> AddConversationAsync(ConversationData data)
    {

        var exist = await db.Projects.AnyAsync(x => x.ID == data.projectId);
        if (!exist) return ServiceResult.Fail("Project doesn't exist");

        var conversation = new DbConversation
        {
            Title = data.title,
            ProjectID = data.projectId,
            CreatedAtUtc = DateTime.UtcNow,
            UpdatedAtUtc = DateTime.UtcNow
        };
        db.Conversations.Add(conversation);
        await db.SaveChangesAsync();
        int id = conversation.ID;
        return ServiceResult.Success(id);
        //Id return????????????????????????????????,

    }
    public async Task<ServiceResult> LoadConversationsAsync(ProjectID id)
    {
        var exist = await db.Projects.AnyAsync(x => x.ID == id.id);
        if (!exist) return ServiceResult.Fail("Project doesn't exist");

        var conv = await db.Conversations
        .Where(c => c.ProjectID == id.id)
        .Include(c => c.Messages)
        .Select(x => new Conversation
        {
            ID = x.ID,
            Title = x.Title,
            CreatedAtUtc = x.CreatedAtUtc,
            UpdatedAtUtc = x.UpdatedAtUtc,
            Messages = x.Messages
            .Select(m => new Message
            {
                ID = m.ID,
                Role = m.Role,
                Content = m.Content,
                CreatedAtUtc = m.CreatedAtUtc
            })
            .ToList()
        }).ToListAsync();

        return ServiceResult.Success(conv);
        /////nem jó az include még

    }
    public async Task<ServiceResult> DeleteConversationAsync(Id data)
    {
        var exist=await db.Conversations.SingleOrDefaultAsync(x=>x.ID==data.id);
        if(exist==null) return ServiceResult.Fail("Conversation doesn't exist");

        db.Conversations.Remove(exist);
        await db.SaveChangesAsync();
        return ServiceResult.Success();
    }

    public async Task<ServiceResult> RenameConversationAsync(RenameData data)
    {
        var exist=await db.Conversations.SingleOrDefaultAsync(x=>x.ID==data.id);
        if(exist==null) return ServiceResult.Fail("Conversation doesn't exist");

        exist.Title=data.name;
        await db.SaveChangesAsync();
        return ServiceResult.Success();
    }
    public async Task<ServiceResult> AddMessageAsync(MessageData data)
    {
        var exist = await db.Conversations.AnyAsync(x => x.ID == data.convId);
        if (!exist) return ServiceResult.Fail("The conversation doesn't exist.");

        var evidence = data.evidence is { ValueKind: JsonValueKind.Array } element ? element.GetRawText() : null;
        if (evidence != null && evidence.Length > MaxEvidenceLength) evidence = null;

        var message = new DbMessage
        {
            ConversationID = data.convId,
            Role = data.role,
            CreatedAtUtc = DateTime.UtcNow,
            Content = data.content,
            Evidence = evidence
        };
        db.Messages.Add(message);
        await db.SaveChangesAsync();
        return ServiceResult.Success();
    }

    public async Task<ServiceResult> LoadMessagesAsync(Id data)
    {
        var exist = await db.Conversations.AnyAsync(x => x.ID == data.id);
        if (!exist) return ServiceResult.Fail("The conversation doesn't exist.");

        var rows = await db.Messages
        .Where(x => x.ConversationID == data.id)
        .Select(m => new
        {
            m.ID,
            m.Role,
            m.CreatedAtUtc,
            m.Content,
            m.Evidence
        }).ToListAsync();

        var messages = rows.Select(m => new Message
        {
            ID = m.ID,
            Role = m.Role,
            CreatedAtUtc = m.CreatedAtUtc,
            Content = m.Content,
            Evidence = ParseStoredEvidence(m.Evidence)
        }).ToList();

        return ServiceResult.Success(messages);
    }
    private const int MaxEvidenceLength = 256 * 1024;

    private static JsonElement? ParseStoredEvidence(string? raw)
    {
        if (string.IsNullOrEmpty(raw)) return null;
        try
        {
            using var doc = JsonDocument.Parse(raw);
            return doc.RootElement.Clone();
        }
        catch (JsonException)
        {
            return null;
        }
    }

    private async Task<float[]> Embed(HttpClient http, string text)
    {

        var payload = new { model = configuration["AI:EmbedModel"], prompt = text };
        
        var response = await http.PostAsJsonAsync($"{configuration["AI:OllamaUrl"]}/api/embeddings", payload);
        response.EnsureSuccessStatusCode();
    
        using var doc = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        return doc.RootElement.GetProperty("embedding")
           .EnumerateArray()
           .Select(x => x.GetSingle())
           .ToArray();
    }
   public async Task<ServiceResult> SendMessageAsync(int userId,ChatRequest prompt)
{
    try
    {
        httpClient.Timeout = TimeSpan.FromMinutes(5);
        var pythonUrl = $"{configuration["AI:PythonUrl"]}/api/chat/files/send";

        var response = await httpClient.PostAsJsonAsync(pythonUrl,new ChatRequestPython(prompt.prompt,userId, prompt.investigationId,prompt.projectId, prompt.mode));

        var responseBody = await response.Content.ReadAsStringAsync();

        if (!response.IsSuccessStatusCode)
        {
            return ServiceResult.Fail($"Python error: {responseBody}");
        }

        // JSON parse
        var json = JsonDocument.Parse(responseBody);
        var data = json.RootElement.GetProperty("data");

        var answer = data
                        .GetProperty("answer")
                        .GetString() ?? "";

        var evidence = data.TryGetProperty("evidence", out var evidenceElement)
            ? EvidenceJson.ParseList(evidenceElement)
            : new List<Evidence>();

        await AttachFileIdsAsync(prompt.projectId, evidence);

        var status = data.TryGetProperty("status", out var statusElement) && statusElement.ValueKind == JsonValueKind.String
            ? statusElement.GetString()
            : null;

        return ServiceResult.Success(new ChatAnswer(
            answer,
            evidence,
            status,
            Passthrough(data, "citations"),
            Passthrough(data, "execution"),
            Passthrough(data, "rawEvidence"),
            Passthrough(data, "patternAnalysis")));
    }
    catch (Exception ex)
    {
        return ServiceResult.Fail($"Chat failed: {ex.Message}");
    }
}

    private static JsonElement? Passthrough(JsonElement data, string name) =>
        data.TryGetProperty(name, out var element) && element.ValueKind is JsonValueKind.Object or JsonValueKind.Array
            ? element.Clone()
            : null;

    // The AI service only knows repository paths; file IDs live in MSSQL.
    public async Task AttachFileIdsAsync(int projectId, List<Evidence> evidence)
    {
        var codeItems = evidence.OfType<CodeEvidence>().ToList();
        var graphNodes = evidence.OfType<GraphEvidence>().SelectMany(g => g.Nodes).Where(n => n.FilePath != null).ToList();
        var metricItems = evidence.OfType<MetricEvidence>().Where(m => m.FilePath != null).ToList();

        var paths = codeItems.Select(c => EvidenceJson.NormalizePath(c.FilePath))
            .Concat(graphNodes.Select(n => EvidenceJson.NormalizePath(n.FilePath)))
            .Concat(metricItems.Select(m => EvidenceJson.NormalizePath(m.FilePath)))
            .Where(p => p != "")
            .Distinct()
            .ToList();

        if (paths.Count == 0) return;

        var ids = (await db.Files
                .Where(f => f.ProjectID == projectId && paths.Contains(f.RelativePath))
                .Select(f => new { f.ID, f.RelativePath })
                .ToListAsync())
            .GroupBy(f => f.RelativePath)
            .ToDictionary(g => g.Key, g => g.Min(f => f.ID).ToString());

        foreach (var item in codeItems)
        {
            item.FilePath = EvidenceJson.NormalizePath(item.FilePath);
            item.FileId = ids.GetValueOrDefault(item.FilePath);
        }

        foreach (var node in graphNodes)
        {
            node.FilePath = EvidenceJson.NormalizePath(node.FilePath);
            node.FileId = ids.GetValueOrDefault(node.FilePath);
        }

        foreach (var metric in metricItems)
        {
            metric.FilePath = EvidenceJson.NormalizePath(metric.FilePath);
            metric.FileId = ids.GetValueOrDefault(metric.FilePath);
        }
    }
}



