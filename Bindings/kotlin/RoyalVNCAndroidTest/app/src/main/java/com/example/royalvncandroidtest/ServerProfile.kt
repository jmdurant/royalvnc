package com.example.royalvncandroidtest

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

data class ServerProfile(
    val id: String = UUID.randomUUID().toString(),
    val name: String,
    val hostname: String,
    val port: Int = 5900,
    val transport: Transport = Transport.PLAIN,
    val viewOnly: Boolean = false
) {
    fun toJson(): JSONObject = JSONObject().apply {
        put("id", id)
        put("name", name)
        put("hostname", hostname)
        put("port", port)
        put("transport", transport.name)
        put("viewOnly", viewOnly)
    }

    companion object {
        fun fromJson(json: JSONObject): ServerProfile = ServerProfile(
            id = json.getString("id"),
            name = json.getString("name"),
            hostname = json.getString("hostname"),
            port = json.optInt("port", 5900),
            transport = Transport.valueOf(json.optString("transport", Transport.PLAIN.name)),
            viewOnly = json.optBoolean("viewOnly", false)
        )
    }
}

class ProfileStore(private val context: Context) {
    private val prefs: SharedPreferences =
        context.getSharedPreferences("server_profiles", Context.MODE_PRIVATE)

    fun loadProfiles(): List<ServerProfile> {
        val json = prefs.getString("profiles", null) ?: return emptyList()
        return try {
            val array = JSONArray(json)
            (0 until array.length()).map { ServerProfile.fromJson(array.getJSONObject(it)) }
        } catch (_: Exception) {
            emptyList()
        }
    }

    fun saveProfiles(profiles: List<ServerProfile>) {
        val array = JSONArray()
        profiles.forEach { array.put(it.toJson()) }
        prefs.edit().putString("profiles", array.toString()).apply()
    }

    fun saveProfile(profile: ServerProfile) {
        val profiles = loadProfiles()
        val old = profiles.firstOrNull { it.id == profile.id }
        val updated = if (old == null) profiles + profile else profiles.map { if (it == old) profile else it }
        saveProfiles(updated)
        old?.let { deleteUnusedCredential(it, updated) }
    }

    fun removeProfile(id: String) {
        val profiles = loadProfiles()
        val updated = profiles.filter { it.id != id }
        saveProfiles(updated)
        profiles.firstOrNull { it.id == id }?.let { deleteUnusedCredential(it, updated) }
    }

    private fun deleteUnusedCredential(old: ServerProfile, remaining: List<ServerProfile>) {
        if (remaining.none { it.hostname == old.hostname && it.port == old.port && it.transport == old.transport }) {
            CredentialStore(context, old.transport).deleteCredentials(old.hostname, old.port)
        }
    }
}
