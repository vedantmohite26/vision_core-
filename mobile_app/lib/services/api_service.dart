import 'dart:async';
import 'dart:convert';
import 'package:http/http.dart' as http;
import 'package:shared_preferences/shared_preferences.dart';
import 'package:flutter/foundation.dart';

class ApiService {
  static const String keyBaseUrl = 'baseUrl';
  String baseUrl = 'https://education-assured-physician-enables.trycloudflare.com'; // Default fallback

  ApiService() {
    _loadBaseUrl();
  }

  Future<void> _loadBaseUrl() async {
    final prefs = await SharedPreferences.getInstance();
    baseUrl = prefs.getString(keyBaseUrl) ?? baseUrl;
  }

  Future<void> saveBaseUrl(String url) async {
    final prefs = await SharedPreferences.getInstance();
    // basic validation
    if (!url.startsWith('http')) {
      url = 'http://$url';
    }
    baseUrl = url.replaceAll(RegExp(r'/$'), ''); // remove trailing slash
    await prefs.setString(keyBaseUrl, baseUrl);
  }

  Future<Map<String, dynamic>?> fetchStats() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/stats')).timeout(const Duration(seconds: 3));
      if (response.statusCode == 200) {
        return jsonDecode(response.body);
      }
    } catch (e) {
      debugPrint('Error fetching stats: $e');
    }
    return null;
  }

  Future<Map<String, dynamic>?> fetchStatus() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/status')).timeout(const Duration(seconds: 3));
      if (response.statusCode == 200) {
        return jsonDecode(response.body);
      }
    } catch (e) {
      debugPrint('Error fetching status: $e');
    }
    return null;
  }

  Future<Map<String, dynamic>?> fetchEnergyLive() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/api/energy_live')).timeout(const Duration(seconds: 3));
      if (response.statusCode == 200) {
        return jsonDecode(response.body);
      }
    } catch (e) {
      debugPrint('Error fetching energy live: $e');
    }
    return null;
  }

  Future<Map<String, dynamic>?> fetchHistoryStats() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/api/history_stats')).timeout(const Duration(seconds: 5));
      if (response.statusCode == 200) return jsonDecode(response.body);
    } catch (e) {
      debugPrint('Error fetching history stats: $e');
    }
    return null;
  }

  Future<Map<String, dynamic>?> fetchAuditLogs() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/api/history')).timeout(const Duration(seconds: 5));
      if (response.statusCode == 200) return jsonDecode(response.body);
    } catch (e) {
      debugPrint('Error fetching history logs: $e');
    }
    return null;
  }

  Future<Map<String, dynamic>?> fetchServerSettings() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/api/settings')).timeout(const Duration(seconds: 5));
      if (response.statusCode == 200) return jsonDecode(response.body);
    } catch (e) {
      debugPrint('Error fetching server settings: $e');
    }
    return null;
  }

  Future<bool> updateServerSettings(Map<String, dynamic> payload) async {
    try {
      final response = await http.post(
        Uri.parse('$baseUrl/api/settings'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode(payload),
      ).timeout(const Duration(seconds: 5));
      return response.statusCode == 200;
    } catch (e) {
      debugPrint('Error updating server settings: $e');
    }
    return false;
  }

  Future<Map<String, dynamic>?> generateReport(String date) async {
    try {
      final response = await http.post(
        Uri.parse('$baseUrl/api/generate_report'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'date': date}),
      ).timeout(const Duration(seconds: 10));
      if (response.statusCode == 200) return jsonDecode(response.body);
    } catch (e) {
      debugPrint('Error generating report: $e');
    }
    return null;
  }

  Future<List<dynamic>?> fetchReports() async {
    try {
      final response = await http.get(Uri.parse('$baseUrl/api/reports')).timeout(const Duration(seconds: 5));
      if (response.statusCode == 200) {
        final data = jsonDecode(response.body);
        return data['reports'];
      }
    } catch (e) {
      debugPrint('Error fetching reports: $e');
    }
    return null;
  }
}
