import 'package:flutter/services.dart';

abstract interface class SessionVault {
  Future<String?> read();
  Future<void> write(String value);
  Future<void> clear();
}

class AndroidSessionVault implements SessionVault {
  const AndroidSessionVault();

  static const _channel = MethodChannel('in.nammaride/session');

  @override
  Future<String?> read() => _channel.invokeMethod<String>('read');

  @override
  Future<void> write(String value) =>
      _channel.invokeMethod<void>('write', {'session': value});

  @override
  Future<void> clear() => _channel.invokeMethod<void>('clear');
}
