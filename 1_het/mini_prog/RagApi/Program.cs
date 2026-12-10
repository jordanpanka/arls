using System.Text;
using System.Text.Json;
using UglyToad.PdfPig;
using DocumentFormat.OpenXml.Packaging;
using ef;
using Microsoft.EntityFrameworkCore;
using Microsoft.AspNetCore.Authentication.JwtBearer;
using Microsoft.IdentityModel.Tokens;
using Microsoft.IdentityModel.Logging;
using Microsoft.AspNetCore.Builder;
using Microsoft.Extensions.DependencyInjection;
using System;
using Microsoft.Extensions.Configuration;
using System.Threading.Tasks;
using Minio;

var builder = WebApplication.CreateBuilder(args);
IdentityModelEventSource.ShowPII = true;

builder.Services.AddHttpClient("default", c =>
{
    c.Timeout = TimeSpan.FromMinutes(5);
});
builder.Services.AddDbContext<CodeDbContext>(options =>
    options.UseSqlServer(
        builder.Configuration.GetConnectionString("Default")
    ));
//JWt 
var jwtKey = builder.Configuration["Jwt:Key"];
var keyBytes = Encoding.UTF8.GetBytes(jwtKey!);
builder.Services
  .AddAuthentication(JwtBearerDefaults.AuthenticationScheme)
  .AddJwtBearer(options =>
  {
      options.TokenValidationParameters = new TokenValidationParameters
      {
          ValidateIssuer = true,
          ValidateAudience = true,
          ValidateLifetime = true,
          ValidateIssuerSigningKey = true,

          ValidIssuer = builder.Configuration["Jwt:Issuer"],
          ValidAudience = builder.Configuration["Jwt:Audience"],
          IssuerSigningKey = new SymmetricSecurityKey(keyBytes),

          ClockSkew = TimeSpan.FromMinutes(1)
      };

      options.Events = new JwtBearerEvents
      {
          OnAuthenticationFailed = context =>
          {
              Console.WriteLine("JWT ERROR: " + context.Exception.Message);
              return Task.CompletedTask;
          }
      };
      options.Events = new JwtBearerEvents
      {
          OnMessageReceived = context =>
            {
                Console.WriteLine("RAW AUTH HEADER: " + context.Request.Headers.Authorization);
                return Task.CompletedTask;
            },
          OnAuthenticationFailed = context =>
            {
                Console.WriteLine("JWT ERROR: " + context.Exception);
                return Task.CompletedTask;
            }
      };
  });
builder.Services.AddSingleton<IMinioClient>(sp =>
{
    var config = sp.GetRequiredService<IConfiguration>();

    return new MinioClient()
        .WithEndpoint(config["Minio:Endpoint"] ?? "localhost:9000")
        .WithCredentials(
            config["Minio:AccessKey"] ?? "miniorag",
            config["Minio:SecretKey"] ?? "miniorag")
        .WithSSL(bool.TryParse(config["Minio:UseSsl"], out var ssl) && ssl)
        .Build();
});
builder.Services.AddAuthorization();
//add services
builder.Services.AddScoped<AuthService>();
builder.Services.AddScoped<JwtService>();
builder.Services.AddScoped<ProjectService>();

builder.Services.AddHttpClient<FileService>(c =>
{

    c.Timeout = TimeSpan.FromMinutes(60);
});

builder.Services.AddHttpClient<GitHubService>(c =>
{
    c.Timeout = TimeSpan.FromMinutes(10);
});
builder.Services.AddScoped<RepositoryIngestService>();

builder.Services.AddSingleton<RepositoryIngestQueue>();
builder.Services.AddHostedService<RepositoryIngestWorker>();
builder.Services.AddScoped<ChatService>();
builder.Services.AddScoped<MinioService>();
builder.Services.AddScoped<SourceAccessService>();

builder.Services.Configure<MetricsOptions>(builder.Configuration.GetSection("Metrics"));
builder.Services.AddScoped<MetricsService>();
builder.Services.AddHttpClient<MetricsAnalysisService>(c =>
{
    c.Timeout = TimeSpan.FromMinutes(30);
});
builder.Services.AddSingleton<MetricsAnalysisQueue>();
builder.Services.AddHostedService<MetricsAnalysisWorker>();


//controllers
builder.Services.AddControllers();

builder.Services.AddEndpointsApiExplorer();
builder.Services.AddSwaggerGen();

//preact,frontend
builder.Services.AddCors(options =>
{
    options.AddPolicy("frontend",
        policy =>
        {
            policy
                .WithOrigins("http://localhost:5173")
                .AllowAnyHeader()
                .AllowAnyMethod();
        });
});

var app = builder.Build();
app.UseSwagger();
app.UseSwaggerUI();
using (var scope = app.Services.CreateScope())
{
    var db = scope.ServiceProvider.GetRequiredService<CodeDbContext>();
    db.Database.Migrate();
}

const string Qdrant = "http://localhost:6333";
const string Collection = "docs";
const string Ollama = "http://localhost:11434";
const string Embed_model = "embeddinggemma:latest";
const string Gen_model = "llama3";

static async Task EnsureCollection(HttpClient http, string qdrantUrl, string collection)
{
    var get = await http.GetAsync($"{qdrantUrl}/collections/{collection}");
    if (get.IsSuccessStatusCode) return;

    var createPayload = new
    {
        vectors = new
        {
            code = new
            {
                size = 768,
                distance = "Cosine"
            },
            summary = new
            {
                size = 768,
                distance = "Cosine"
            },
            text = new
            {
                size = 768,
                distance = "Cosine"
            }
        }
    };

    var create = await http.PutAsJsonAsync(
        $"{qdrantUrl}/collections/{collection}",
        createPayload
    );

    create.EnsureSuccessStatusCode();
}
app.Lifetime.ApplicationStarted.Register(() =>
{

    var qdrantUrl = app.Configuration["Ai:QdrantUrl"] ?? Qdrant;
    var qdrantCollection = app.Configuration["Ai:Collection"] ?? Collection;
    var logger = app.Services.GetRequiredService<ILogger<Program>>();

    _ = Task.Run(async () =>
    {
    
        try
        {
            using var scopeHttp = new HttpClient();
            await EnsureCollection(scopeHttp, qdrantUrl, qdrantCollection);
            logger.LogInformation(
                "Qdrant collection '{Collection}' ready at {Url}",
                qdrantCollection, qdrantUrl);
        }
        catch (Exception ex)
        {
            logger.LogError(ex,
                "Failed to ensure Qdrant collection '{Collection}' at {Url}",
                qdrantCollection, qdrantUrl);
        }
    });
});

app.UseCors("frontend");

app.UseAuthentication();
app.UseAuthorization();

app.MapControllers();

app.Run();





