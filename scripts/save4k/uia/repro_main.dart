// Semantics churn for flutter/flutter#195399: children of labelled and of
// unlabelled (ignored) container nodes are added, removed and relabelled
// every few milliseconds, so an accessibility client walking the tree asks
// for children that a newer tree no longer has. The unpatched Windows
// embedder dereferences the null lookup in
// FlutterPlatformNodeDelegate::ChildAtIndex.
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
  var _groups = 6;
  var _tick = 0;
  late final Timer _timer;

  @override
  void initState() {
    super.initState();
    _timer = Timer.periodic(const Duration(milliseconds: 4), (_) {
      setState(() {
        _tick++;
        _groups = 1 + _random.nextInt(10);
      });
    });
  }

  @override
  void dispose() {
    _timer.cancel();
    super.dispose();
  }

  Widget _row(int group, int i) {
    // Every third row loses its label for a tick: an empty static-text node
    // is ignored, so the parent's unignored children shift.
    final label = (i + _tick) % 3 == 0 ? '' : 'row $group.$i at $_tick';
    return Semantics(
      key: ValueKey('r$group.$i'),
      container: true,
      label: label,
      child: SizedBox(height: 6, width: 20.0 + i),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(title: Text('UIA churn $_tick')),
      body: ListView(
        children: [
          for (var g = 0; g < _groups; g++)
            Semantics(
              key: ValueKey('g$g'),
              container: true,
              // Odd groups are unlabelled containers (ignored nodes).
              label: g.isEven ? 'group $g' : '',
              child: Column(
                children: [
                  for (var i = 0; i < _random.nextInt(12); i++) _row(g, i),
                ],
              ),
            ),
        ],
      ),
    );
  }
}
