import 'package:flutter/material.dart';
import '../services/api_service.dart';
import '../services/notification_service.dart';
import 'package:provider/provider.dart';

class SettingsScreen extends StatefulWidget {
  const SettingsScreen({super.key});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  final _ipController = TextEditingController();
  final _emailController = TextEditingController();
  final _whatsappController = TextEditingController();
  final _roomController = TextEditingController();
  final _delayController = TextEditingController();
  bool _isLoading = true;

  @override
  void initState() {
    super.initState();
    _loadSettings();
  }

  Future<void> _loadSettings() async {
    setState(() => _isLoading = true);
    final api = Provider.of<ApiService>(context, listen: false);
    _ipController.text = api.baseUrl;

    final data = await api.fetchServerSettings();
    if (data != null && mounted) {
      _emailController.text = data['receiver_email'] ?? '';
      _whatsappController.text = data['whatsapp_receiver'] ?? '';
      _roomController.text = data['room_name'] ?? '';
      _delayController.text = (data['alert_delay'] ?? 0).toString();
    }
    
    if (mounted) {
      setState(() => _isLoading = false);
    }
  }

  void _saveSettings() async {
    final api = Provider.of<ApiService>(context, listen: false);
    await api.saveBaseUrl(_ipController.text.trim());

    final payload = {
      "receiver_email": _emailController.text.trim(),
      "whatsapp_receiver": _whatsappController.text.trim(),
      "room_name": _roomController.text.trim(),
      "alert_delay": int.tryParse(_delayController.text.trim()) ?? 15,
    };

    final scaffold = ScaffoldMessenger.of(context);
    final success = await api.updateServerSettings(payload);

    if (success) {
      scaffold.showSnackBar(
        SnackBar(content: Text('All settings synced to Server!'), backgroundColor: Colors.green),
      );
    } else {
      scaffold.showSnackBar(
        SnackBar(content: Text('Saved IP but failed to sync Server configs. Connection issue?'), backgroundColor: Colors.redAccent),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('Settings')),
      body: _isLoading 
        ? Center(child: CircularProgressIndicator()) 
        : ListView(
        padding: const EdgeInsets.all(16.0),
        children: [
          _buildCard(
            'Connection Setup',
            [
              _buildInput('Server IP & Port', _ipController, Icons.link, 'e.g. 192.168.1.100:5000'),
            ],
          ),
          SizedBox(height: 16),
          _buildCard(
            'Server Settings (HUD Config)',
            [
              _buildInput('Room Name', _roomController, Icons.meeting_room, 'Meeting Room 1'),
              SizedBox(height: 12),
              _buildInput('Alert Delay (seconds)', _delayController, Icons.timer, 'e.g. 15', isNumber: true),
            ],
          ),
          SizedBox(height: 16),
          _buildCard(
            'Notification Endpoints',
            [
              _buildInput('Receiver Email', _emailController, Icons.email, 'admin@company.com'),
              SizedBox(height: 12),
              _buildInput('WhatsApp Number', _whatsappController, Icons.chat, '+1234567890'),
            ],
          ),
          SizedBox(height: 24),
          ElevatedButton.icon(
            onPressed: () {
              NotificationService().requestPermissions();
              NotificationService().showNotification(
                title: 'Test Alert: 🔔',
                body: 'Push Alerts are fully enabled and working on your device!',
              );
            },
            icon: Icon(Icons.notifications_active),
            label: Text('Enable & Test Local Push Alerts'),
            style: ElevatedButton.styleFrom(
              minimumSize: Size(double.infinity, 50),
              backgroundColor: Colors.blueAccent.withOpacity(0.2),
            ),
          ),
          SizedBox(height: 16),
          ElevatedButton(
            onPressed: _saveSettings,
            style: ElevatedButton.styleFrom(
              minimumSize: Size(double.infinity, 54),
              backgroundColor: Colors.blueAccent,
            ),
            child: Text('Save & Sync Settings', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: Colors.white)),
          ),
          SizedBox(height: 32),
        ],
      ),
    );
  }

  Widget _buildCard(String title, List<Widget> children) {
    return Card(
      elevation: 2,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
      child: Padding(
        padding: EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(title, style: Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold)),
            SizedBox(height: 16),
            ...children,
          ],
        ),
      ),
    );
  }

  Widget _buildInput(String label, TextEditingController controller, IconData icon, String hint, {bool isNumber = false}) {
    return TextField(
      controller: controller,
      decoration: InputDecoration(
        labelText: label,
        hintText: hint,
        prefixIcon: Icon(icon, color: Colors.blueAccent),
        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12)),
        contentPadding: EdgeInsets.symmetric(horizontal: 16, vertical: 12),
      ),
      keyboardType: isNumber ? TextInputType.number : TextInputType.text,
    );
  }
}
