import 'dart:async';
import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

/// A widget that renders a live MJPEG stream from a URL.
/// No external packages needed — decodes the multipart/x-mixed-replace
/// boundary frames directly from the HTTP byte stream.
class MjpegView extends StatefulWidget {
  final String streamUrl;
  final BoxFit fit;
  final double? width;
  final double? height;

  const MjpegView({
    super.key,
    required this.streamUrl,
    this.fit = BoxFit.contain,
    this.width,
    this.height,
  });

  @override
  State<MjpegView> createState() => _MjpegViewState();
}

class _MjpegViewState extends State<MjpegView> {
  Uint8List? _currentFrame;
  bool _isLoading = true;
  bool _hasError = false;
  String _errorMessage = '';
  StreamSubscription? _subscription;
  http.Client? _client;

  @override
  void initState() {
    super.initState();
    _startStream();
  }

  @override
  void didUpdateWidget(covariant MjpegView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.streamUrl != widget.streamUrl) {
      _stopStream();
      _startStream();
    }
  }

  @override
  void dispose() {
    _stopStream();
    super.dispose();
  }

  void _stopStream() {
    _subscription?.cancel();
    _subscription = null;
    _client?.close();
    _client = null;
  }

  Future<void> _startStream() async {
    setState(() {
      _isLoading = true;
      _hasError = false;
    });

    try {
      _client = http.Client();
      final request = http.Request('GET', Uri.parse(widget.streamUrl));
      final response = await _client!.send(request);

      if (response.statusCode != 200) {
        if (mounted) {
          setState(() {
            _hasError = true;
            _errorMessage = 'Server returned ${response.statusCode}';
            _isLoading = false;
          });
        }
        return;
      }

      // Parse the MJPEG multipart stream
      final List<int> buffer = [];
      bool inImage = false;

      _subscription = response.stream.listen(
        (chunk) {
          buffer.addAll(chunk);

          // Search for JPEG markers in the buffer
          while (buffer.length > 2) {
            if (!inImage) {
              // Looking for JPEG start: 0xFF 0xD8
              final startIdx = _findPattern(buffer, [0xFF, 0xD8]);
              if (startIdx == -1) {
                // Keep last byte in case it's 0xFF
                if (buffer.length > 1) {
                  buffer.removeRange(0, buffer.length - 1);
                }
                break;
              }
              // Remove everything before the JPEG start
              buffer.removeRange(0, startIdx);
              inImage = true;
            }

            if (inImage) {
              // Looking for JPEG end: 0xFF 0xD9
              final endIdx = _findPattern(buffer, [0xFF, 0xD9]);
              if (endIdx == -1) {
                break; // Need more data
              }

              // Extract the complete JPEG frame
              final frameEnd = endIdx + 2;
              final frame = Uint8List.fromList(buffer.sublist(0, frameEnd));
              buffer.removeRange(0, frameEnd);
              inImage = false;

              // Update display
              if (mounted) {
                setState(() {
                  _currentFrame = frame;
                  _isLoading = false;
                });
              }
            }
          }
        },
        onError: (error) {
          if (mounted) {
            setState(() {
              _hasError = true;
              _errorMessage = 'Stream error: $error';
              _isLoading = false;
            });
          }
          // Auto-reconnect after 3 seconds
          Future.delayed(const Duration(seconds: 3), () {
            if (mounted) _startStream();
          });
        },
        onDone: () {
          // Stream ended, try to reconnect
          Future.delayed(const Duration(seconds: 2), () {
            if (mounted) _startStream();
          });
        },
      );
    } catch (e) {
      if (mounted) {
        setState(() {
          _hasError = true;
          _errorMessage = 'Connection failed';
          _isLoading = false;
        });
        // Auto-reconnect after 3 seconds
        Future.delayed(const Duration(seconds: 3), () {
          if (mounted) _startStream();
        });
      }
    }
  }

  /// Find a byte pattern in a list, returns index or -1.
  int _findPattern(List<int> data, List<int> pattern) {
    for (int i = 0; i <= data.length - pattern.length; i++) {
      bool match = true;
      for (int j = 0; j < pattern.length; j++) {
        if (data[i + j] != pattern[j]) {
          match = false;
          break;
        }
      }
      if (match) return i;
    }
    return -1;
  }

  @override
  Widget build(BuildContext context) {
    if (_isLoading) {
      return SizedBox(
        width: widget.width,
        height: widget.height ?? 220,
        child: const Center(
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              CircularProgressIndicator(strokeWidth: 2),
              SizedBox(height: 12),
              Text(
                'Connecting to live feed...',
                style: TextStyle(color: Colors.grey, fontSize: 12),
              ),
            ],
          ),
        ),
      );
    }

    if (_hasError) {
      return SizedBox(
        width: widget.width,
        height: widget.height ?? 220,
        child: Center(
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              const Icon(Icons.videocam_off, size: 40, color: Colors.grey),
              const SizedBox(height: 8),
              Text(
                _errorMessage,
                style: const TextStyle(color: Colors.grey, fontSize: 12),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              const Text(
                'Reconnecting...',
                style: TextStyle(color: Colors.blueAccent, fontSize: 11),
              ),
            ],
          ),
        ),
      );
    }

    if (_currentFrame != null) {
      return ClipRRect(
        borderRadius: BorderRadius.circular(12),
        child: Image.memory(
          _currentFrame!,
          fit: widget.fit,
          width: widget.width,
          height: widget.height,
          gaplessPlayback: true, // Prevents flicker between frames
        ),
      );
    }

    return SizedBox(
      width: widget.width,
      height: widget.height ?? 220,
    );
  }
}
