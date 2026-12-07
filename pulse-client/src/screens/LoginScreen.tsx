import React, { useState, useEffect } from 'react';
import { View, Text, TextInput, TouchableOpacity, StyleSheet, Alert } from 'react-native';
import { api } from './api';

export default function LoginScreen() {
  const [phone, setPhone] = useState('+910000000001');
  const [code, setCode] = useState('');
  const [otpSent, setOtpSent] = useState(false);
  const [token, setToken] = useState('');
  const [balance, setBalance] = useState<number | null>(null);
  const [call, setCall] = useState<any>(null);
  const [starting, setStarting] = useState(false);
  const [syncedAt, setSyncedAt] = useState(Date.now());
  const [, setTick] = useState(0);

  // Save the latest call state from the server and note when we got it
  const applyCall = (r: any) => {
    setCall(r);
    setBalance(r.balance);
    setSyncedAt(Date.now());
  };

  // While a call is active, ask the server for its status every 15 seconds
  useEffect(() => {
    if (!call || call.status !== 'active') return;
    const id = setInterval(async () => {
      try {
        const r = await api(`/calls/${call.call_id}/heartbeat`, 'POST', undefined, token);
        applyCall(r);
      } catch (e: any) {
        console.log(e.message);
      }
    }, 15000);
    return () => clearInterval(id);
  }, [call?.call_id, call?.status]);

  // Redraw the screen every second so the timer ticks
  useEffect(() => {
    if (!call || call.status !== 'active') return;
    const id = setInterval(() => setTick((t) => t + 1), 1000);
    return () => clearInterval(id);
  }, [call?.call_id, call?.status]);

  const sendOtp = async () => {
    try {
      const r = await api('/auth/otp/request', 'POST', { phone });
      setCode(r.dev_code); // dev only: fills the OTP automatically
      setOtpSent(true);
    } catch (e: any) {
      Alert.alert('Error', e.message);
    }
  };

  const verifyOtp = async () => {
    try {
      const r = await api('/auth/otp/verify', 'POST', { phone, code });
      setToken(r.token);
      const w = await api('/wallet', 'GET', undefined, r.token);
      setBalance(w.balance);
    } catch (e: any) {
      Alert.alert('Error', e.message);
    }
  };

  const topUp = async () => {
    try {
      const r = await api('/wallet/topup', 'POST', { amount: 50 }, token);
      setBalance(r.balance);
    } catch (e: any) {
      Alert.alert('Error', e.message);
    }
  };

  const startCall = async () => {
    if (starting) return; // ignore a second tap while the first is running
    setStarting(true);
    try {
      const r = await api('/calls', 'POST', { listener_id: 2 }, token);
      applyCall(r);
    } catch (e: any) {
      Alert.alert('Error', e.message);
    } finally {
      setStarting(false);
    }
  };

  const endCall = async () => {
    try {
      const r = await api(`/calls/${call.call_id}/end`, 'POST', undefined, token);
      applyCall(r);
    } catch (e: any) {
      Alert.alert('Error', e.message);
    }
  };

  // Screen 3: call screen
  if (token && call) {
    const active = call.status === 'active';
    const extra = active ? Math.floor((Date.now() - syncedAt) / 1000) : 0;
    const elapsed = call.elapsed_seconds + extra;
    const timeLeft = Math.max(0, call.seconds_remaining - extra);
    return (
      <View style={styles.container}>
        <Text style={styles.title}>{active ? 'On call with CHAITHU' : 'Call ended'}</Text>
        <Text style={styles.balance}>Time: {elapsed}s</Text>
        <Text style={styles.balance}>Minutes billed: {call.minutes_billed}</Text>
        <Text style={styles.balance}>Balance: Rs {balance}</Text>
        {active && <Text style={styles.balance}>Time left: {timeLeft}s</Text>}
        {active && <Text style={styles.small}>Last heartbeat: {extra}s ago (every 15s)</Text>}
        {!active && call.ended_reason === 'balance_zero' && (
          <Text style={styles.balance}>Ended: balance ran out</Text>
        )}
        <TouchableOpacity
          style={[styles.button, { marginTop: 24 }]}
          onPress={active ? endCall : () => setCall(null)}
        >
          <Text style={styles.buttonText}>{active ? 'End call' : 'Back'}</Text>
        </TouchableOpacity>
      </View>
    );
  }

  // Screen 2: home screen after login
  if (token) {
    return (
      <View style={styles.container}>
        <Text style={styles.title}>Logged in</Text>
        <Text style={styles.balance}>Balance: Rs {balance}</Text>
        <TouchableOpacity style={[styles.button, { marginTop: 24 }]} onPress={topUp}>
          <Text style={styles.buttonText}>Top up Rs 50</Text>
        </TouchableOpacity>
        <TouchableOpacity
          style={[styles.button, { marginTop: 16, opacity: starting ? 0.5 : 1 }]}
          onPress={startCall}
          disabled={starting}
        >
          <Text style={styles.buttonText}>Call CHAITHU (Rs 1/min)</Text>
        </TouchableOpacity>
      </View>
    );
  }

  // Screen 1: login
  return (
    <View style={styles.container}>
      <Text style={styles.title}>Pulse</Text>
      <TextInput style={styles.input} placeholder="Phone" value={phone} onChangeText={setPhone} />
      {otpSent && (
        <TextInput style={styles.input} placeholder="OTP" value={code} onChangeText={setCode} />
      )}
      <TouchableOpacity style={styles.button} onPress={otpSent ? verifyOtp : sendOtp}>
        <Text style={styles.buttonText}>{otpSent ? 'Verify OTP' : 'Send OTP'}</Text>
      </TouchableOpacity>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', padding: 24 },
  title: { fontSize: 32, fontWeight: 'bold', textAlign: 'center', marginBottom: 32 },
  balance: { fontSize: 20, textAlign: 'center', marginBottom: 8 },
  small: { fontSize: 14, textAlign: 'center', color: '#666', marginBottom: 8 },
  input: { borderWidth: 1, borderColor: '#ccc', borderRadius: 8, padding: 12, marginBottom: 16 },
  button: { backgroundColor: '#6C47FF', padding: 14, borderRadius: 8, alignItems: 'center' },
  buttonText: { color: '#fff', fontWeight: '600', fontSize: 16 },
});