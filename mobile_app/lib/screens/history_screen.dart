import 'dart:async';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:url_launcher/url_launcher.dart';
import '../services/api_service.dart';

class HistoryScreen extends StatefulWidget {
  const HistoryScreen({super.key});

  @override
  State<HistoryScreen> createState() => _HistoryScreenState();
}

class _HistoryScreenState extends State<HistoryScreen> {
  Map<String, dynamic>? _historicStats;
  List<dynamic> _auditLogs = [];
  List<dynamic> _reportsList = [];
  bool _isLoading = true;
  bool _isGenerating = false;

  @override
  void initState() {
    super.initState();
    _fetchHistoryData();
  }

  Future<void> _fetchHistoryData() async {
    setState(() => _isLoading = true);
    final api = Provider.of<ApiService>(context, listen: false);
    
    final stats = await api.fetchHistoryStats();
    final logsObj = await api.fetchAuditLogs();
    final reports = await api.fetchReports();
    
    if (mounted) {
      setState(() {
        if (stats != null) _historicStats = stats;
        if (logsObj != null && logsObj['entries'] != null) {
          _auditLogs = List.from(logsObj['entries']).reversed.toList();
        }
        if (reports != null) _reportsList = reports;
        _isLoading = false;
      });
    }
  }

  Future<void> _generateNewReport() async {
    setState(() => _isGenerating = true);
    final api = Provider.of<ApiService>(context, listen: false);
    final today = DateTime.now().toIso8601String().split('T')[0];
    
    final result = await api.generateReport(today);
    if (mounted) {
      if (result != null && result['success'] == true) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Report generated successfully!'), backgroundColor: Colors.green),
        );
        _fetchHistoryData(); // refresh list
      } else {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Failed to generate report.'), backgroundColor: Colors.redAccent),
        );
      }
      setState(() => _isGenerating = false);
    }
  }

  Future<void> _downloadReport(String urlPart) async {
    final api = Provider.of<ApiService>(context, listen: false);
    final fullUrl = Uri.parse('${api.baseUrl}$urlPart');
    
    if (!await launchUrl(fullUrl, mode: LaunchMode.externalApplication)) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text('Could not open download link.')),
        );
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text('Audit & History Logs'),
        actions: [
          IconButton(
            icon: Icon(Icons.refresh),
            onPressed: _fetchHistoryData,
          )
        ],
      ),
      body: _isLoading
          ? Center(child: CircularProgressIndicator())
          : RefreshIndicator(
              onRefresh: _fetchHistoryData,
              child: ListView(
                padding: EdgeInsets.all(16),
                children: [
                  _buildStatsCard(),
                  SizedBox(height: 24),
                  _buildGenerateSection(),
                  SizedBox(height: 24),
                  Text('Available PDF Reports', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                  SizedBox(height: 8),
                  _buildReportsSection(),
                  SizedBox(height: 24),
                  Text('Recent Audit Records', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                  SizedBox(height: 8),
                  _buildAuditList(),
                  SizedBox(height: 40),
                ],
              ),
            ),
    );
  }

  Widget _buildStatsCard() {
    if (_historicStats == null) return SizedBox();
    
    final totalIncidents = _historicStats!['total_incidents'] ?? 0;
    final totalMoneyWasted = _historicStats!['total_money_wasted'] ?? 0;
    final totalMoneySaved = _historicStats!['total_money_saved'] ?? 0;
    
    return Card(
      elevation: 4,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      child: Padding(
        padding: EdgeInsets.all(20),
        child: Column(
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _statNode(Icons.warning_amber, 'Total Incidents', '$totalIncidents'),
                _statNode(Icons.money_off, 'All-Time Loss', '₹$totalMoneyWasted'),
              ],
            ),
            SizedBox(height: 16),
            Divider(),
            SizedBox(height: 8),
            _statNode(Icons.savings, 'All-Time Saved', '₹$totalMoneySaved', color: Colors.green),
          ],
        ),
      ),
    );
  }

  Widget _statNode(IconData icon, String label, String value, {Color color = Colors.blueAccent}) {
    return Column(
      children: [
        Icon(icon, size: 32, color: color),
        SizedBox(height: 6),
        Text(value, style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
        Text(label, style: TextStyle(color: Colors.grey, fontSize: 12)),
      ],
    );
  }

  Widget _buildAuditList() {
    if (_auditLogs.isEmpty) {
      return Padding(
        padding: const EdgeInsets.all(32.0),
        child: Center(
          child: Text('No historical logs found.', style: TextStyle(color: Colors.grey)),
        ),
      );
    }

    return ListView.builder(
      physics: NeverScrollableScrollPhysics(),
      shrinkWrap: true,
      itemCount: _auditLogs.length > 50 ? 50 : _auditLogs.length, // Show up to 50
      itemBuilder: (context, index) {
        final log = _auditLogs[index];
        final dur = log['Duration_Seconds']?.toString() ?? '0';
        final durNum = double.tryParse(dur) ?? 0;
        final durStr = durNum > 60 ? '${(durNum/60).toStringAsFixed(1)}m' : '${durNum.toStringAsFixed(0)}s';
        
        DateTime? ts;
        try {
          ts = DateTime.parse(log['Timestamp']);
        } catch (_) {}
        
        final timeStr = ts != null 
            ? '${ts.year}-${ts.month.toString().padLeft(2, '0')}-${ts.day.toString().padLeft(2, '0')} ${ts.hour.toString().padLeft(2, '0')}:${ts.minute.toString().padLeft(2, '0')}' 
            : log['Timestamp'] ?? 'Unknown';

        return Card(
          margin: EdgeInsets.symmetric(vertical: 4),
          color: Theme.of(context).cardColor.withOpacity(0.5),
          child: ListTile(
            leading: Icon(Icons.timer_off, color: Colors.orangeAccent),
            title: Text('Wasted: $durStr'),
            subtitle: Text(timeStr),
            trailing: Text(
              'Cost: ₹${log['Money_Wasted_INR'] ?? '0.0'}',
              style: TextStyle(color: Colors.redAccent, fontWeight: FontWeight.bold),
            ),
          ),
        );
      },
    );
  }

  Widget _buildGenerateSection() {
    return Container(
      padding: EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.blueAccent.withOpacity(0.1),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.blueAccent.withOpacity(0.3)),
      ),
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('Generate Daily Audit', style: TextStyle(fontWeight: FontWeight.bold, fontSize: 16)),
                Text('Compile all waste data into a PDF', style: TextStyle(color: Colors.grey, fontSize: 12)),
              ],
            ),
          ),
          ElevatedButton(
            onPressed: _isGenerating ? null : _generateNewReport,
            child: _isGenerating 
              ? SizedBox(height: 20, width: 20, child: CircularProgressIndicator(strokeWidth: 2))
              : Text('Generate Now'),
          )
        ],
      ),
    );
  }

  Widget _buildReportsSection() {
    if (_reportsList.isEmpty) {
      return Container(
        padding: EdgeInsets.all(24),
        child: Center(child: Text('No PDF reports available yet.', style: TextStyle(color: Colors.grey))),
      );
    }

    return ListView.builder(
      physics: NeverScrollableScrollPhysics(),
      shrinkWrap: true,
      itemCount: _reportsList.length,
      itemBuilder: (context, index) {
        final report = _reportsList[index];
        return Card(
          child: ListTile(
            leading: Icon(Icons.picture_as_pdf, color: Colors.redAccent),
            title: Text(report['filename'] ?? 'Report'),
            subtitle: Text('${report['created']} • ${report['size_kb']} KB'),
            trailing: IconButton(
              icon: Icon(Icons.download),
              onPressed: () => _downloadReport(report['download_url']),
            ),
          ),
        );
      },
    );
  }
}
