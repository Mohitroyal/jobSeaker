package com.jobapply.swarm

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Dashboard
import androidx.compose.material.icons.filled.List
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = getSharedPreferences("swarm_prefs", Context.MODE_PRIVATE)
        setContent {
            MaterialTheme(colorScheme = darkColorScheme()) {
                SwarmControlApp(
                    initialUrl = prefs.getString("base_url", "https://jobseaker.onrender.com") ?: "https://jobseaker.onrender.com",
                    initialKey = prefs.getString("api_key", "") ?: "",
                    onSavePrefs = { url, key ->
                        prefs.edit().putString("base_url", url).putString("api_key", key).apply()
                    }
                )
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SwarmControlApp(
    initialUrl: String,
    initialKey: String,
    onSavePrefs: (String, String) -> Unit
) {
    val scope = rememberCoroutineScope()
    var baseUrl by remember { mutableStateOf(initialUrl) }
    var apiKey by remember { mutableStateOf(initialKey) }
    val client = remember(baseUrl, apiKey) { SwarmApiClient(baseUrl, apiKey) }

    var selectedTab by remember { mutableIntStateOf(0) }
    var stats by remember { mutableStateOf(SwarmStats()) }
    var jobs by remember { mutableStateOf<List<JobItem>>(emptyList()) }
    var apps by remember { mutableStateOf<List<JobItem>>(emptyList()) }
    var config by remember { mutableStateOf(SwarmConfig()) }
    var profile by remember { mutableStateOf(CandidateProfileSummary()) }
    var companies by remember { mutableStateOf(CompaniesConfig()) }
    var banner by remember { mutableStateOf("Tap Refresh or configure your Render URL in Connect.") }
    var loading by remember { mutableStateOf(false) }

    fun refreshAll() {
        scope.launch {
            loading = true
            try {
                stats = client.fetchStats()
                config = client.fetchConfig()
                jobs = client.fetchJobs()
                apps = client.fetchApplications()
                profile = client.fetchProfile()
                companies = client.fetchCompanies()
                banner = "Connected • ${stats.totalJobsDiscovered} jobs tracked"
            } catch (e: Exception) {
                banner = "Connection error: ${e.message}"
            } finally {
                loading = false
            }
        }
    }

    LaunchedEffect(Unit) { refreshAll() }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("kulodu", fontWeight = FontWeight.Bold) },
                actions = {
                    IconButton(onClick = { refreshAll() }) {
                        Icon(Icons.Default.Refresh, contentDescription = "Refresh")
                    }
                }
            )
        },
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = selectedTab == 0,
                    onClick = { selectedTab = 0 },
                    icon = { Icon(Icons.Default.Dashboard, contentDescription = null) },
                    label = { Text("Dashboard") }
                )
                NavigationBarItem(
                    selected = selectedTab == 1,
                    onClick = { selectedTab = 1 },
                    icon = { Icon(Icons.Default.List, contentDescription = null) },
                    label = { Text("Jobs") }
                )
                NavigationBarItem(
                    selected = selectedTab == 2,
                    onClick = { selectedTab = 2 },
                    icon = { Icon(Icons.Default.Build, contentDescription = null) },
                    label = { Text("Controls") }
                )
                NavigationBarItem(
                    selected = selectedTab == 3,
                    onClick = { selectedTab = 3 },
                    icon = { Icon(Icons.Default.Settings, contentDescription = null) },
                    label = { Text("Connect") }
                )
            }
        }
    ) { padding ->
        Column(modifier = Modifier.padding(padding).fillMaxSize()) {
            if (loading) {
                LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
            }
            Surface(
                color = MaterialTheme.colorScheme.surfaceVariant,
                modifier = Modifier.fillMaxWidth()
            ) {
                Text(
                    text = banner,
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.padding(horizontal = 16.dp, vertical = 8.dp)
                )
            }

            when (selectedTab) {
                0 -> DashboardTab(
                    stats = stats,
                    onRunOnce = {
                        scope.launch {
                            try {
                                banner = client.triggerRunOnce()
                                refreshAll()
                            } catch (e: Exception) {
                                banner = "Error: ${e.message}"
                            }
                        }
                    },
                    onToggleDaemon = { target ->
                        scope.launch {
                            try {
                                val running = client.setDaemon(target)
                                banner = if (running) "24/7 Daemon started" else "24/7 Daemon stopped"
                                refreshAll()
                            } catch (e: Exception) {
                                banner = "Error: ${e.message}"
                            }
                        }
                    }
                )
                1 -> JobsTab(jobs = jobs, applications = apps)
                2 -> ControlsTab(
                    config = config,
                    profile = profile,
                    companies = companies,
                    onSaveConfig = { dry, minScore, maxDay, poll ->
                        scope.launch {
                            try {
                                config = client.updateConfig(dry, minScore, maxDay, poll)
                                banner = "Config updated (DRY_RUN=${config.dryRun})"
                                refreshAll()
                            } catch (e: Exception) {
                                banner = "Error: ${e.message}"
                            }
                        }
                    },
                    onSaveProfile = { roles, locs, notice, ctc ->
                        scope.launch {
                            try {
                                profile = client.updateProfile(roles, locs, notice, ctc)
                                banner = "Profile updated & re-parsed"
                            } catch (e: Exception) {
                                banner = "Error: ${e.message}"
                            }
                        }
                    },
                    onSaveCompanies = { gh, lv, ab, sq ->
                        scope.launch {
                            try {
                                companies = client.updateCompanies(gh, lv, ab, sq)
                                banner = "Discovery bot targets updated"
                            } catch (e: Exception) {
                                banner = "Error: ${e.message}"
                            }
                        }
                    },
                    onParseResume = {
                        scope.launch {
                            try {
                                banner = client.parseResume()
                                refreshAll()
                            } catch (e: Exception) {
                                banner = "Error: ${e.message}"
                            }
                        }
                    }
                )
                3 -> ConnectTab(
                    baseUrl = baseUrl,
                    apiKey = apiKey,
                    onSaveAndTest = { newUrl, newKey ->
                        baseUrl = newUrl
                        apiKey = newKey
                        onSavePrefs(newUrl, newKey)
                        scope.launch {
                            try {
                                val ok = SwarmApiClient(newUrl, newKey).checkHealth()
                                banner = if (ok) "Health OK! Connected to backend." else "Unexpected health response."
                                if (ok) refreshAll()
                            } catch (e: Exception) {
                                banner = "Failed to connect: ${e.message}"
                            }
                        }
                    }
                )
            }
        }
    }
}

@Composable
fun DashboardTab(
    stats: SwarmStats,
    onRunOnce: () -> Unit,
    onToggleDaemon: (Boolean) -> Unit
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            AssistChip(
                onClick = {},
                label = { Text(if (stats.dryRun) "MODE: DRY-RUN" else "MODE: LIVE APPLY") },
                colors = AssistChipDefaults.assistChipColors(
                    labelColor = if (stats.dryRun) Color(0xFFFFD54F) else Color(0xFF81C784)
                )
            )
            AssistChip(
                onClick = {},
                label = { Text(if (stats.daemonRunning) "DAEMON: RUNNING" else "DAEMON: STOPPED") }
            )
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            val latestRun = stats.recentRuns.firstOrNull()
            val totalRejected = (stats.byStatus["skipped_low_score"] ?: 0) +
                (stats.byStatus["skipped_gated"] ?: 0) +
                (stats.byStatus["failed"] ?: 0)
            Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("Swarm Overview", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                Text("Scraped (Latest Run): ${latestRun?.scrapedCount ?: 0}")
                Text("Matched (Latest Run): ${latestRun?.matchedCount ?: 0}")
                Text("Rejected / Skipped (Latest Run): ${latestRun?.skippedCount ?: 0}")
                HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
                Text("Saved Jobs in DB: ${stats.totalJobsDiscovered}")
                Text("Total Rejected / Gated in DB: $totalRejected")
                Text("Submitted Today: ${stats.submittedToday} / ${stats.maxApplicationsPerDay}")
                Text("Dry-Run Ready Today: ${stats.dryRunToday}")
                Text("Min Match Score: ${stats.minMatchScore}/100")
                if (stats.byStatus.isNotEmpty()) {
                    HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
                    stats.byStatus.forEach { (k, v) ->
                        Text("$k: $v", style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }

        Button(
            onClick = onRunOnce,
            enabled = !stats.cycleInProgress,
            modifier = Modifier.fillMaxWidth()
        ) {
            Text(if (stats.cycleInProgress) "Cycle Running..." else "Run Discovery & Apply Cycle Now")
        }

        OutlinedButton(
            onClick = { onToggleDaemon(!stats.daemonRunning) },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text(if (stats.daemonRunning) "Stop 24/7 Daemon" else "Start 24/7 Daemon")
        }

        if (stats.recentRuns.isNotEmpty()) {
            Card(modifier = Modifier.fillMaxWidth()) {
                Column(modifier = Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text("Recent Bot Runs", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    stats.recentRuns.forEach { run ->
                        Text(
                            "Run #${run.id}: scraped=${run.scrapedCount}, matched=${run.matchedCount}, submitted=${run.submittedCount}, skipped=${run.skippedCount}",
                            style = MaterialTheme.typography.bodySmall
                        )
                        if (run.errorText.isNotBlank()) {
                            Text("Errors: ${run.errorText}", style = MaterialTheme.typography.labelSmall, color = Color(0xFFFF8A80))
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun JobsTab(jobs: List<JobItem>, applications: List<JobItem>) {
    var showAppsOnly by remember { mutableStateOf(false) }
    val itemsList = if (showAppsOnly) applications else jobs
    val context = LocalContext.current

    Column(modifier = Modifier.fillMaxSize().padding(12.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(bottom = 8.dp)) {
            FilterChip(
                selected = !showAppsOnly,
                onClick = { showAppsOnly = false },
                label = { Text("Discovered (${jobs.size})") }
            )
            FilterChip(
                selected = showAppsOnly,
                onClick = { showAppsOnly = true },
                label = { Text("Applications (${applications.size})") }
            )
        }

        if (itemsList.isEmpty()) {
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text("No items yet. Run a cycle from Dashboard.")
            }
        } else {
            LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                items(itemsList) { item ->
                    var expanded by remember { mutableStateOf(false) }
                    Card(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clickable { expanded = !expanded }
                    ) {
                        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween
                            ) {
                                Text(item.company, fontWeight = FontWeight.Bold)
                                Text("${item.matchScore}/100 • ${item.status}", style = MaterialTheme.typography.labelMedium)
                            }
                            Text(item.title, style = MaterialTheme.typography.titleSmall)
                            Text(item.location.ifBlank { "Location not listed" }, style = MaterialTheme.typography.bodySmall)
                            if (expanded) {
                                if (item.whatThisJobIs.isNotBlank()) {
                                    HorizontalDivider(modifier = Modifier.padding(vertical = 4.dp))
                                    Text(item.whatThisJobIs, style = MaterialTheme.typography.bodySmall)
                                }
                                if (item.jobUrl.isNotBlank()) {
                                    TextButton(onClick = {
                                        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(item.jobUrl)))
                                    }) {
                                        Text("Open Job Link")
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun ControlsTab(
    config: SwarmConfig,
    profile: CandidateProfileSummary,
    companies: CompaniesConfig,
    onSaveConfig: (Boolean, Int, Int, Int) -> Unit,
    onSaveProfile: (List<String>, List<String>, Int, String) -> Unit,
    onSaveCompanies: (List<String>, List<String>, List<String>, List<String>) -> Unit,
    onParseResume: () -> Unit
) {
    var dryRun by remember(config) { mutableStateOf(config.dryRun) }
    var minScore by remember(config) { mutableStateOf(config.minMatchScore.toString()) }
    var maxPerDay by remember(config) { mutableStateOf(config.maxApplicationsPerDay.toString()) }
    var pollMins by remember(config) { mutableStateOf(config.pollIntervalMinutes.toString()) }

    var rolesText by remember(profile) { mutableStateOf(profile.targetRoles.joinToString(", ")) }
    var locsText by remember(profile) { mutableStateOf(profile.preferredLocations.joinToString(", ")) }
    var noticeText by remember(profile) { mutableStateOf(profile.noticePeriodDays.toString()) }
    var ctcText by remember(profile) { mutableStateOf(profile.expectedCtcLpa) }

    var ghText by remember(companies) { mutableStateOf(companies.greenhouse.joinToString(", ")) }
    var lvText by remember(companies) { mutableStateOf(companies.lever.joinToString(", ")) }
    var abText by remember(companies) { mutableStateOf(companies.ashby.joinToString(", ")) }
    var sqText by remember(companies) { mutableStateOf(companies.searchQueries.joinToString(", ")) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        Text("Agent Controls", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically
        ) {
            Text("DRY_RUN Mode (Safe Preview)")
            Switch(checked = dryRun, onCheckedChange = { dryRun = it })
        }
        OutlinedTextField(value = minScore, onValueChange = { minScore = it }, label = { Text("Min Match Score (0-100)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = maxPerDay, onValueChange = { maxPerDay = it }, label = { Text("Max Applications / Day") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = pollMins, onValueChange = { pollMins = it }, label = { Text("Poll Interval (Minutes)") }, modifier = Modifier.fillMaxWidth())
        Button(
            onClick = {
                onSaveConfig(
                    dryRun,
                    minScore.toIntOrNull() ?: 75,
                    maxPerDay.toIntOrNull() ?: 15,
                    pollMins.toIntOrNull() ?: 60
                )
            },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Save Agent Controls")
        }

        HorizontalDivider(modifier = Modifier.padding(vertical = 6.dp))
        Text("Candidate Profile (${profile.fullName})", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        OutlinedTextField(value = rolesText, onValueChange = { rolesText = it }, label = { Text("Target Roles (comma-separated)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = locsText, onValueChange = { locsText = it }, label = { Text("Preferred Locations (comma-separated)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = noticeText, onValueChange = { noticeText = it }, label = { Text("Notice Period (days)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = ctcText, onValueChange = { ctcText = it }, label = { Text("Expected CTC (LPA)") }, modifier = Modifier.fillMaxWidth())

        Button(
            onClick = {
                val roles = rolesText.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                val locs = locsText.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                onSaveProfile(roles, locs, noticeText.toIntOrNull() ?: 15, ctcText.trim())
            },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Save Profile Preferences")
        }
        OutlinedButton(onClick = onParseResume, modifier = Modifier.fillMaxWidth()) {
            Text("Re-Parse Master Resume")
        }

        HorizontalDivider(modifier = Modifier.padding(vertical = 6.dp))
        Text("Discovery Bot Targets", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        OutlinedTextField(value = ghText, onValueChange = { ghText = it }, label = { Text("Greenhouse Slugs") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = lvText, onValueChange = { lvText = it }, label = { Text("Lever Slugs") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = abText, onValueChange = { abText = it }, label = { Text("Ashby Slugs") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = sqText, onValueChange = { sqText = it }, label = { Text("Search Queries") }, modifier = Modifier.fillMaxWidth())
        Button(
            onClick = {
                val splitCsv = { s: String -> s.split(",").map { it.trim() }.filter { it.isNotEmpty() } }
                onSaveCompanies(splitCsv(ghText), splitCsv(lvText), splitCsv(abText), splitCsv(sqText))
            },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Save Bot Targets")
        }
    }
}

@Composable
fun ConnectTab(
    baseUrl: String,
    apiKey: String,
    onSaveAndTest: (String, String) -> Unit
) {
    var urlInput by remember(baseUrl) { mutableStateOf(baseUrl) }
    var keyInput by remember(apiKey) { mutableStateOf(apiKey) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        Text("Render Backend Connection", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        OutlinedTextField(
            value = urlInput,
            onValueChange = { urlInput = it },
            label = { Text("Backend URL (e.g. https://jobapply-swarm-api.onrender.com)") },
            modifier = Modifier.fillMaxWidth()
        )
        OutlinedTextField(
            value = keyInput,
            onValueChange = { keyInput = it },
            label = { Text("SWARM_API_KEY (optional if unset on server)") },
            modifier = Modifier.fillMaxWidth()
        )
        Button(
            onClick = { onSaveAndTest(urlInput.trim(), keyInput.trim()) },
            modifier = Modifier.fillMaxWidth()
        ) {
            Text("Save & Test Connection")
        }
    }
}
