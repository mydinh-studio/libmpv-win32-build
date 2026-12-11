// Semantics churn for flutter/flutter#195399: a list whose children are
// added and removed every few milliseconds, so an accessibility client that
// read a child count can ask for an index that a newer tree no longer has.
// That lookup returns null and the unpatched Windows embedder dereferences it
// in FlutterPlatformNodeDelegate::ChildAtIndex.
import 'dart:async';
import 'dart:math';

import 'package:flutter/material.dart';

void main() => runApp(const MaterialApp(home: ChurnPage()));

class ChurnPage extends StatefulWidget {
  const ChurnPage({super.key});

  @override
  State<ChurnPage> createState() => _ChurnPageState();
}

class _ChurnPageState extends State<ChurnPage> {
  final _random = Random(195399);
  var _count = 20;
  var _tick = 0;
  late final Timer _timer;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(milliseconds: 4), (_) {
      setState(() {
        _tick++;
        // Shrinks and grows by a lot at once so stale indices are common.
        _count = _random.nextInt(40);
      });
    });
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('UIA churn $_tick')),
      body: Column(
        children: [
          for (var i = 0; i < _count; i++)
            Semantics(
              key: ValueKey(i),
              label: 'row $i of $_count at $_tick',
              button: true,
              child: Text('row $i'),
            ),
        ],
      ),
    );
  }
}
