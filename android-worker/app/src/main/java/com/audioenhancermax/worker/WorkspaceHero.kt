package com.audioenhancermax.worker

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.sin

internal enum class WorkspaceGraphic { Studio, Verify, Link }

@Composable
internal fun WorkspaceHero(
    title: String,
    detail: String,
    graphic: WorkspaceGraphic,
    accent: Color,
    actions: @Composable ColumnScope.() -> Unit,
) {
    val ink by animateColorAsState(accent, tween(durationMillis = 220), label = "Workflow accent")
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(26.dp),
        color = WorkspaceSurface,
    ) {
        BoxWithConstraints(Modifier.fillMaxWidth().padding(20.dp)) {
            if (maxWidth >= 500.dp) {
                Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
                    WorkspaceGraphicView(graphic, ink, Modifier.weight(.9f).height(176.dp))
                    Column(Modifier.weight(1.1f), verticalArrangement = Arrangement.spacedBy(14.dp)) {
                        HeroHeading(title, detail)
                        actions()
                    }
                }
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    HeroHeading(title, detail)
                    WorkspaceGraphicView(graphic, ink, Modifier.fillMaxWidth().height(100.dp))
                    actions()
                }
            }
        }
    }
}

@Composable
private fun HeroHeading(title: String, detail: String) {
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(title, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        Text(detail, style = MaterialTheme.typography.bodyMedium, color = WorkspaceMuted)
    }
}

/** Instrument diagrams are illustrative. No waveform or measurement is implied here. */
@Composable
private fun WorkspaceGraphicView(graphic: WorkspaceGraphic, ink: Color, modifier: Modifier) {
    Canvas(modifier.background(WorkspaceBackground, RoundedCornerShape(16.dp))) {
        val width = size.width
        val height = size.height
        val mid = height * .50f
        val px = 1.dp.toPx()
        val grid = ink.copy(alpha = .14f)
        val glow = ink.copy(alpha = .18f)
        drawRoundRect(
            brush = Brush.linearGradient(listOf(ink.copy(alpha = .13f), Color.Transparent)),
            cornerRadius = CornerRadius(14.dp.toPx()),
        )
        for (row in 1..5) {
            val y = height * row / 6f
            drawLine(grid, Offset(width * .06f, y), Offset(width * .94f, y), px)
        }
        for (col in 1..11) {
            val x = width * col / 12f
            drawLine(grid, Offset(x, height * .13f), Offset(x, height * .87f), px)
        }
        when (graphic) {
            WorkspaceGraphic.Studio -> {
                drawRoundRect(glow, Offset(width * .48f, height * .15f), Size(width * .26f, height * .7f), CornerRadius(7.dp.toPx()))
                for (index in 0..55) {
                    val progress = index / 55f
                    val x = width * (.065f + .87f * progress)
                    val contour = .56f * exp(-((progress - .29f) * 7f).let { it * it }) +
                        .69f * exp(-((progress - .68f) * 9f).let { it * it })
                    val envelope = height * (.05f + contour * (.26f + .25f * abs(sin(index * 2.45f))))
                    drawLine(ink.copy(alpha = if (progress in 0.48f..0.74f) .94f else .62f),
                        Offset(x, mid - envelope), Offset(x, mid + envelope), 2.dp.toPx(), StrokeCap.Round)
                }
                val marker = width * .62f
                drawLine(ink, Offset(marker, height * .13f), Offset(marker, height * .88f), px)
                drawCircle(ink, 3.dp.toPx(), Offset(marker, height * .14f))
            }
            WorkspaceGraphic.Verify -> {
                val center = Offset(width * .5f, mid)
                for (ring in 1..3) {
                    drawCircle(ink.copy(alpha = .29f + ring * .10f), height * .115f * ring, center,
                        style = Stroke(if (ring == 3) 2.dp.toPx() else px))
                }
                for (x in listOf(width * .26f, width * .74f)) {
                    drawLine(ink, Offset(x - 9 * px, mid), Offset(x + 9 * px, mid), 2.dp.toPx(), StrokeCap.Round)
                    drawLine(ink, Offset(x, mid - 9 * px), Offset(x, mid + 9 * px), 2.dp.toPx(), StrokeCap.Round)
                }
                drawCircle(ink, 3.dp.toPx(), center)
            }
            WorkspaceGraphic.Link -> {
                val left = Offset(width * .24f, mid)
                val right = Offset(width * .76f, mid)
                drawLine(ink, left, right, 2.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(5 * px, 5 * px)))
                for (node in listOf(left, right)) {
                    drawCircle(WorkspaceBackground, height * .19f, node)
                    drawCircle(ink.copy(alpha = .12f), height * .19f, node)
                    drawCircle(ink, height * .19f, node, style = Stroke(2.dp.toPx()))
                    drawCircle(ink, height * .048f, node)
                }
            }
        }
    }
}
