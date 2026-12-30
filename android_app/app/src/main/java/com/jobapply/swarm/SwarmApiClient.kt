package com.jobapply.swarm

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

data class AgentRunItem(
    val id: Int,
    val scrapedCount: Int,
    val matchedCount: Int,
    val submittedCount: Int,
    val skippedCount: Int,
    val errorText: String,
    val finishedAt: String
)

data class CompaniesConfig(
    val greenhouse: List<String> = emptyList(),
    val lever: List<String> = emptyList(),
    val ashby: List<String> = emptyList(),
    val searchQueries: List<String> = emptyList()
)

data class SwarmStats(
    val totalJobsDiscovered: Int = 0,
    val submittedToday: Int = 0,
    val dryRunToday: Int = 0,
    val maxApplicationsPerDay: Int = 15,
    val minMatchScore: Int = 75,
    val dryRun: Boolean = true,
    val daemonRunning: Boolean = false,
    val cycleInProgress: Boolean = false,
    val byStatus: Map<String, Int> = emptyMap(),
    val recentRuns: List<AgentRunItem> = emptyList()
)

data class JobItem(
    val id: Int,
    val company: String,
    val title: String,
    val location: String,
    val source: String,
    val jobUrl: String,
    val whatThisJobIs: String,
    val matchScore: Int,
    val status: String
)

data class SwarmConfig(
    val dryRun: Boolean = true,
    val minMatchScore: Int = 75,
    val maxApplicationsPerDay: Int = 15,
    val pollIntervalMinutes: Int = 60,
    val daemonRunning: Boolean = false
)

data class CandidateProfileSummary(
    val fullName: String = "",
    val email: String = "",
    val targetRoles: List<String> = emptyList(),
    val preferredLocations: List<String> = emptyList(),
    val noticePeriodDays: Int = 15,
    val expectedCtcLpa: String = "",
    val skillsCount: Int = 0
)

class SwarmApiClient(
    var baseUrl: String,
    var apiKey: String
) {
    private fun normalizedBase(): String = baseUrl.trim().trimEnd('/')

    private suspend fun request(
        method: String,
        path: String,
        body: JSONObject? = null
    ): JSONObject = withContext(Dispatchers.IO) {
        val url = URL("${normalizedBase()}$path")
        val conn = (url.openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 15000
            readTimeout = 25000
            setRequestProperty("Accept", "application/json")
            if (apiKey.isNotBlank()) {
                setRequestProperty("X-API-Key", apiKey.trim())
            }
            if (body != null) {
                doOutput = true
                setRequestProperty("Content-Type", "application/json")
            }
        }

        if (body != null) {
            OutputStreamWriter(conn.outputStream, Charsets.UTF_8).use { writer ->
                writer.write(body.toString())
                writer.flush()
            }
        }

        val code = conn.responseCode
        val stream = if (code in 200..299) conn.inputStream else (conn.errorStream ?: conn.inputStream)
        val raw = BufferedReader(InputStreamReader(stream, Charsets.UTF_8)).use { it.readText() }
        conn.disconnect()

        if (code !in 200..299) {
            val cleanMsg = if (raw.trimStart().startsWith("<")) {
                "Server temporarily unavailable (Render restarting or out of memory)"
            } else {
                raw.take(200)
            }
            throw RuntimeException("HTTP $code: $cleanMsg")
        }
        if (raw.isBlank()) JSONObject() else JSONObject(raw)
    }

    suspend fun checkHealth(): Boolean {
        val res = request("GET", "/health")
        return res.optString("status") == "ok"
    }

    suspend fun fetchStats(): SwarmStats {
        val res = request("GET", "/api/stats")
        val statusObj = res.optJSONObject("applications_by_status") ?: JSONObject()
        val statusMap = mutableMapOf<String, Int>()
        statusObj.keys().forEach { k -> statusMap[k] = statusObj.optInt(k, 0) }
        val runsArr = res.optJSONArray("recent_runs") ?: JSONArray()
        val runsList = mutableListOf<AgentRunItem>()
        for (i in 0 until runsArr.length()) {
            val r = runsArr.getJSONObject(i)
            runsList.add(
                AgentRunItem(
                    id = r.optInt("id"),
                    scrapedCount = r.optInt("scraped_count", 0),
                    matchedCount = r.optInt("matched_count", 0),
                    submittedCount = r.optInt("submitted_count", 0),
                    skippedCount = r.optInt("skipped_count", 0),
                    errorText = r.optString("error_text", ""),
                    finishedAt = r.optString("finished_at", "")
                )
            )
        }
        return SwarmStats(
            totalJobsDiscovered = res.optInt("total_jobs_discovered", 0),
            submittedToday = res.optInt("submitted_today", 0),
            dryRunToday = res.optInt("dry_run_today", 0),
            maxApplicationsPerDay = res.optInt("max_applications_per_day", 15),
            minMatchScore = res.optInt("min_match_score", 75),
            dryRun = res.optBoolean("dry_run", true),
            daemonRunning = res.optBoolean("daemon_running", false),
            cycleInProgress = res.optBoolean("cycle_in_progress", false),
            byStatus = statusMap,
            recentRuns = runsList
        )
    }

    suspend fun fetchJobs(): List<JobItem> {
        val res = request("GET", "/api/jobs?limit=50")
        val arr = res.optJSONArray("jobs") ?: JSONArray()
        val list = mutableListOf<JobItem>()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            list.add(
                JobItem(
                    id = o.optInt("id"),
                    company = o.optString("company"),
                    title = o.optString("title"),
                    location = o.optString("location"),
                    source = o.optString("source"),
                    jobUrl = o.optString("job_url"),
                    whatThisJobIs = o.optString("what_this_job_is"),
                    matchScore = o.optInt("match_score", 0),
                    status = o.optString("application_status", "discovered")
                )
            )
        }
        return list
    }

    suspend fun fetchApplications(): List<JobItem> {
        val res = request("GET", "/api/applications?limit=50")
        val arr = res.optJSONArray("applications") ?: JSONArray()
        val list = mutableListOf<JobItem>()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            list.add(
                JobItem(
                    id = o.optInt("id"),
                    company = o.optString("company"),
                    title = o.optString("title"),
                    location = o.optString("location"),
                    source = "application",
                    jobUrl = o.optString("job_url"),
                    whatThisJobIs = o.optString("what_this_job_is"),
                    matchScore = o.optInt("match_score", 0),
                    status = o.optString("status", "")
                )
            )
        }
        return list
    }

    suspend fun fetchConfig(): SwarmConfig {
        val res = request("GET", "/api/config")
        return SwarmConfig(
            dryRun = res.optBoolean("dry_run", true),
            minMatchScore = res.optInt("min_match_score", 75),
            maxApplicationsPerDay = res.optInt("max_applications_per_day", 15),
            pollIntervalMinutes = res.optInt("poll_interval_minutes", 60),
            daemonRunning = res.optBoolean("daemon_running", false)
        )
    }

    suspend fun updateConfig(
        dryRun: Boolean,
        minMatchScore: Int,
        maxPerDay: Int,
        pollMinutes: Int
    ): SwarmConfig {
        val body = JSONObject().apply {
            put("dry_run", dryRun)
            put("min_match_score", minMatchScore)
            put("max_applications_per_day", maxPerDay)
            put("poll_interval_minutes", pollMinutes)
        }
        val res = request("PATCH", "/api/config", body)
        return SwarmConfig(
            dryRun = res.optBoolean("dry_run", dryRun),
            minMatchScore = res.optInt("min_match_score", minMatchScore),
            maxApplicationsPerDay = res.optInt("max_applications_per_day", maxPerDay),
            pollIntervalMinutes = res.optInt("poll_interval_minutes", pollMinutes),
            daemonRunning = res.optBoolean("daemon_running", false)
        )
    }

    suspend fun fetchProfile(): CandidateProfileSummary {
        val res = request("GET", "/api/profile")
        val rolesArr = res.optJSONArray("target_roles") ?: JSONArray()
        val locsArr = res.optJSONArray("preferred_locations") ?: JSONArray()
        val skillsArr = res.optJSONArray("skills") ?: JSONArray()
        val faq = res.optJSONObject("faq") ?: JSONObject()
        return CandidateProfileSummary(
            fullName = res.optString("full_name"),
            email = res.optString("email"),
            targetRoles = List(rolesArr.length()) { rolesArr.optString(it) },
            preferredLocations = List(locsArr.length()) { locsArr.optString(it) },
            noticePeriodDays = faq.optInt("notice_period_days", 15),
            expectedCtcLpa = faq.optString("expected_ctc_lpa", ""),
            skillsCount = skillsArr.length()
        )
    }

    suspend fun updateProfile(
        targetRoles: List<String>,
        preferredLocations: List<String>,
        noticeDays: Int,
        expectedCtc: String
    ): CandidateProfileSummary {
        val body = JSONObject().apply {
            put("target_roles", JSONArray(targetRoles))
            put("preferred_locations", JSONArray(preferredLocations))
            put("notice_period_days", noticeDays)
            put("expected_ctc_lpa", expectedCtc)
        }
        request("PUT", "/api/profile", body)
        return fetchProfile()
    }

    suspend fun triggerRunOnce(): String {
        val res = request("POST", "/api/run-once", JSONObject())
        return res.optString("message", "Triggered")
    }

    suspend fun setDaemon(running: Boolean): Boolean {
        val res = request("POST", if (running) "/api/daemon/start" else "/api/daemon/stop", JSONObject())
        return res.optBoolean("daemon_running", running)
    }

    suspend fun parseResume(): String {
        val res = request("POST", "/api/parse-resume", JSONObject())
        return "Parsed ${res.optString("full_name")} (${res.optInt("skills_count")} skills)"
    }

    suspend fun fetchCompanies(): CompaniesConfig {
        val res = request("GET", "/api/companies")
        fun toList(key: String): List<String> {
            val arr = res.optJSONArray(key) ?: JSONArray()
            return List(arr.length()) { arr.optString(it) }
        }
        return CompaniesConfig(
            greenhouse = toList("greenhouse"),
            lever = toList("lever"),
            ashby = toList("ashby"),
            searchQueries = toList("search_queries")
        )
    }

    suspend fun updateCompanies(
        greenhouse: List<String>,
        lever: List<String>,
        ashby: List<String>,
        searchQueries: List<String>
    ): CompaniesConfig {
        val body = JSONObject().apply {
            put("greenhouse", JSONArray(greenhouse))
            put("lever", JSONArray(lever))
            put("ashby", JSONArray(ashby))
            put("search_queries", JSONArray(searchQueries))
        }
        request("PUT", "/api/companies", body)
        return fetchCompanies()
    }
}
