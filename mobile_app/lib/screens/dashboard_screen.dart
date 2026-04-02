import 'dart:async';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import '../services/api_service.dart';
import '../services/notification_service.dart';
import '../widgets/mjpeg_view.dart';

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({super.key});

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  Timer? _timer;
  Map<String, dynamic>? _stats;
  Map<String, dynamic>? _energy;
  Map<String, dynamic>? _status;
  bool _wasWasting = false;
  bool _hasConnectionError = false;
  bool _showLiveFeed = true;

  @override
  void initState() {
    super.initState();
    NotificationService().requestPermissions();
    _fetchData();
    _timer = Timer.periodic(Duration(seconds: 2), (timer) => _fetchData());
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _fetchData() async {
    final api = Provider.of<ApiService>(context, listen: false);
    final stats = await api.fetchStats();
    final energy = await api.fetchEnergyLive();
    final statusObj = await api.fetchStatus();
    if (mounted) {
      if (stats == null && _stats == null && statusObj == null && energy == null) {
        setState(() => _hasConnectionError = true);
        return;
      }
      setState(() {
        _hasConnectionError = false;
        if (stats != null) _stats = stats;
        if (energy != null) _energy = energy;
        if (statusObj != null) {
          _status = statusObj;
          final isWasting = statusObj['is_energy_wasted'] ?? false;
          if (isWasting && !_wasWasting) {
             NotificationService().showNotification(
                 title: 'CRITICAL: ENERGY WASTE',
                 body: 'Unnecessary energy leak detected in a vacant sector!',
             );
          }
          _wasWasting = isWasting;
        }
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    if (_hasConnectionError) {
      return Center(
        child: Column(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(Icons.wifi_off, size: 64, color: Colors.redAccent),
            SizedBox(height: 16),
            Text('Cannot Connect to Server', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
            SizedBox(height: 8),
            Text('Please check the Settings tab and\nmake sure your IP is entered correctly.', textAlign: TextAlign.center),
            SizedBox(height: 24),
            ElevatedButton(onPressed: _fetchData, child: Text('Retry Connection'))
          ],
        ),
      );
    }
    if (_stats == null || _status == null || _energy == null) {
      return Center(child: CircularProgressIndicator());
    }

    final isWasting = _status!['is_energy_wasted'] ?? false;
    final personCount = _status!['person_count'] ?? 0;
    final lightStatus = _status!['light_status'] ?? 'Unknown';
    final aiFps = _status!['ai_fps'] ?? 0.0;

    return Scaffold(
      appBar: AppBar(title: Text('VisionCore Dashboard')),
      body: RefreshIndicator(
        onRefresh: _fetchData,
        child: ListView(
          padding: EdgeInsets.all(16),
          children: [
            _buildLiveFeedCard(),
            SizedBox(height: 16),
            _buildStatusCard(isWasting, personCount, lightStatus, aiFps.toString()),
            SizedBox(height: 16),
            _buildEnergyCard(),
            SizedBox(height: 16),
            _buildSystemCard(),
          ],
        ),
      ),
    );
  }

  Widget _buildLiveFeedCard() {
    final api = Provider.of<ApiService>(context, listen: false);
    return Card(
      elevation: 6,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      clipBehavior: Clip.antiAlias,
      child: Column(
        children: [
          InkWell(
            onTap: () => setState(() => _showLiveFeed = !_showLiveFeed),
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: 16, vertical: 12),
              child: Row(
                children: [
                  Icon(Icons.videocam, color: Colors.redAccent, size: 22),
                  SizedBox(width: 10),
                  Text('Live Camera Feed', style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
                  Spacer(),
                  Container(
                    padding: EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                    decoration: BoxDecoration(
                      color: Colors.red.withOpacity(0.2),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Container(width: 8, height: 8, decoration: BoxDecoration(color: Colors.redAccent, shape: BoxShape.circle)),
                        SizedBox(width: 4),
                        Text('LIVE', style: TextStyle(color: Colors.redAccent, fontSize: 11, fontWeight: FontWeight.bold)),
                      ],
                    ),
                  ),
                  SizedBox(width: 8),
                  Icon(_showLiveFeed ? Icons.expand_less : Icons.expand_more, color: Colors.grey),
                ],
              ),
            ),
          ),
          if (_showLiveFeed)
            Container(
              color: Colors.black,
              width: double.infinity,
              height: 240,
              child: MjpegView(
                streamUrl: '${api.baseUrl}/video_feed',
                fit: BoxFit.contain,
                height: 240,
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildStatusCard(bool isWasting, int personCount, String lightStatus, String fps) {
    return Card(
      elevation: 4,
      color: isWasting ? Colors.red.shade900 : Theme.of(context).cardColor,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      child: Padding(
        padding: EdgeInsets.all(20),
        child: Column(
          children: [
            Text(
              isWasting ? 'ENERGY ALERT' : 'System Normal',
              style: TextStyle(fontSize: 22, fontWeight: FontWeight.bold, color: Colors.white),
            ),
            SizedBox(height: 16),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _statRow(Icons.person, 'Occupants', '$personCount'),
                _statRow(Icons.lightbulb, 'Lights', lightStatus),
                _statRow(Icons.speed, 'AI FPS', fps.length > 4 ? fps.substring(0, 4) : fps),
              ],
            )
          ],
        ),
      ),
    );
  }

  Widget _statRow(IconData icon, String label, String val) {
    return Column(
      children: [
        Icon(icon, size: 36, color: Colors.blueAccent),
        SizedBox(height: 8),
        Text(val, style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)),
        Text(label, style: TextStyle(color: Colors.grey, fontSize: 12)),
      ],
    );
  }

  Widget _buildEnergyCard() {
    final moneyWastedToday = _energy!['today']?['money_wasted']?.toString() ?? '0';
    final kwhWastedToday = _energy!['today']?['kwh_wasted']?.toString() ?? '0';
    final wasteMinutesToday = _energy!['today']?['waste_minutes']?.toString() ?? '0';
    final moneyWastedSession = _energy!['session']?['money_wasted']?.toString() ?? '0';
    final kwhWastedSession = _energy!['session']?['kwh_wasted']?.toString() ?? '0';
    final ratePerHour = _energy!['config']?['rate_per_hour']?.toString() ?? '0';
    final bulbWattage = _energy!['config']?['bulb_wattage']?.toString() ?? '0';
    final electricityRate = _energy!['config']?['electricity_rate']?.toString() ?? '0';
    final isWastingNow = _energy!['is_wasting_now'] ?? false;

    return Card(
      elevation: 4,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      child: Padding(
        padding: EdgeInsets.all(20),
        child: Column(
          children: [
            // Header with live indicator
            Row(
              children: [
                Icon(Icons.bolt, color: Colors.amber, size: 24),
                SizedBox(width: 8),
                Text('Energy Metrics', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold)),
                Spacer(),
                if (isWastingNow)
                  Container(
                    padding: EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.red.withOpacity(0.15),
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: Colors.redAccent.withOpacity(0.5)),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(Icons.warning_amber_rounded, color: Colors.redAccent, size: 14),
                        SizedBox(width: 4),
                        Text('WASTING', style: TextStyle(color: Colors.redAccent, fontSize: 11, fontWeight: FontWeight.bold)),
                      ],
                    ),
                  )
                else
                  Container(
                    padding: EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: Colors.green.withOpacity(0.15),
                      borderRadius: BorderRadius.circular(20),
                      border: Border.all(color: Colors.green.withOpacity(0.5)),
                    ),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(Icons.check_circle, color: Colors.green, size: 14),
                        SizedBox(width: 4),
                        Text('EFFICIENT', style: TextStyle(color: Colors.green, fontSize: 11, fontWeight: FontWeight.bold)),
                      ],
                    ),
                  ),
              ],
            ),
            SizedBox(height: 16),

            // Today's waste — prominent
            Container(
              padding: EdgeInsets.all(14),
              decoration: BoxDecoration(
                color: isWastingNow ? Colors.red.withOpacity(0.08) : Colors.blueAccent.withOpacity(0.06),
                borderRadius: BorderRadius.circular(12),
              ),
              child: Row(
                mainAxisAlignment: MainAxisAlignment.spaceAround,
                children: [
                  _energyStat(Icons.currency_rupee, '₹$moneyWastedToday', 'Cost Today', isWastingNow ? Colors.redAccent : Colors.amber),
                  _energyStat(Icons.timer_outlined, '${wasteMinutesToday}m', 'Waste Time', Colors.orangeAccent),
                  _energyStat(Icons.local_fire_department, '₹$ratePerHour/hr', 'Burn Rate', Colors.deepOrange),
                ],
              ),
            ),
            SizedBox(height: 12),

            // kWh Breakdown
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceAround,
              children: [
                _statRow(Icons.bar_chart, 'kWh Today', kwhWastedToday),
                _statRow(Icons.bolt, 'Session Cost', '₹$moneyWastedSession'),
                _statRow(Icons.trending_down, 'kWh Session', kwhWastedSession),
              ],
            ),
            SizedBox(height: 12),
            Divider(height: 1),
            SizedBox(height: 10),

            // Config footer
            Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(Icons.settings, color: Colors.grey, size: 14),
                SizedBox(width: 6),
                Text(
                  '${bulbWattage}W bulbs  •  ₹$electricityRate/kWh',
                  style: TextStyle(color: Colors.grey, fontSize: 11),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  Widget _energyStat(IconData icon, String value, String label, Color color) {
    return Column(
      children: [
        Icon(icon, size: 28, color: color),
        SizedBox(height: 6),
        Text(value, style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold, color: color)),
        SizedBox(height: 2),
        Text(label, style: TextStyle(color: Colors.grey, fontSize: 10)),
      ],
    );
  }

  Widget _buildSystemCard() {
    final uptime = _stats!['uptime'] ?? 'Unknown';
    final engine = _stats!['engine'] ?? 'Unknown';
    
    final hwMap = _stats!['hardware'] as Map<String, dynamic>?;
    final hardwareStr = hwMap != null
        ? '${hwMap['device'].toString().toUpperCase()} - ${hwMap['gpu_name']} (${hwMap['vram']})'
        : 'Unknown';
    
    final bulbWattage = _energy!['config']?['bulb_wattage'] ?? 0;
    final electricityRate = _energy!['config']?['electricity_rate'] ?? 0;

    return Card(
      elevation: 4,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
      child: Padding(
        padding: EdgeInsets.all(20),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Center(child: Text('System Details', style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold))),
            SizedBox(height: 16),
            _infoRow(Icons.timer, 'Uptime', uptime),
            _infoRow(Icons.smart_toy, 'AI Engine', engine),
            _infoRow(Icons.memory, 'Hardware', hardwareStr),
            Divider(),
            _infoRow(Icons.settings, 'Bulb Config', '${bulbWattage}W'),
            _infoRow(Icons.payments, 'Cost Rate', '₹$electricityRate / kWh'),
          ],
        ),
      ),
    );
  }

  Widget _infoRow(IconData icon, String label, String value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6.0),
      child: Row(
        children: [
          Icon(icon, color: Colors.grey, size: 20),
          SizedBox(width: 12),
          Text('$label: ', style: TextStyle(fontWeight: FontWeight.bold, color: Colors.grey.shade400)),
          Expanded(child: Text(value, style: TextStyle(color: Colors.white))),
        ],
      ),
    );
  }
}
