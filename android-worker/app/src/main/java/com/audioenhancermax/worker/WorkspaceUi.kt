package com.audioenhancermax.worker

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.background
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowForward
import androidx.compose.material3.Surface
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

internal val WorkspaceBackground = Color(0xff111218)
internal val WorkspaceSurface = Color(0xff20212a)
internal val WorkspaceLine = Color(0xff3c3e4d)
internal val WorkspaceMint = Color(0xff68e5cb)
internal val WorkspaceMuted = Color(0xffb3b5c5)
internal val WorkspaceAmber = Color(0xffffc381)
internal val WorkspaceIndigo = Color(0xffb8baff)
internal val workspaceColorScheme = darkColorScheme(
    primary = WorkspaceAmber, onPrimary = Color(0xff2e1a09),
    secondary = WorkspaceIndigo, onSecondary = Color(0xff222143),
    secondaryContainer = Color(0xff313149), onSecondaryContainer = Color(0xffe8e7ff),
    background = WorkspaceBackground, surface = WorkspaceSurface,
    onBackground = Color(0xffedf6f5), onSurface = Color(0xffedf6f5),
    onSurfaceVariant = WorkspaceMuted, outline = WorkspaceLine, outlineVariant = WorkspaceLine,
)

@Composable
internal fun WorkspaceCard(
    modifier: Modifier = Modifier,
    content: @Composable ColumnScope.() -> Unit,
) {
    Card(
        modifier = modifier.fillMaxWidth(),
        shape = RoundedCornerShape(22.dp),
        border = BorderStroke(1.dp, WorkspaceLine),
        colors = CardDefaults.cardColors(containerColor = WorkspaceSurface),
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp), content = content)
    }
}

@Composable
internal fun WorkspaceTitle(title: String, help: String? = null) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(title, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
        if (help != null) Text(help, style = MaterialTheme.typography.bodyMedium, color = WorkspaceMuted)
    }
}

@Composable
internal fun WorkspaceSection(title: String, icon: ImageVector) {
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(9.dp)) {
        Icon(icon, contentDescription = null, tint = WorkspaceMint, modifier = Modifier.size(20.dp))
        Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
    }
}

@Composable
internal fun WorkspaceToggle(title: String, checked: Boolean, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(title, modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
        Switch(checked = checked, onCheckedChange = onChange, enabled = enabled)
    }
}


@Composable
internal fun WorkspaceEntry(
    title: String,
    detail: String,
    icon: ImageVector,
    tint: Color,
    onClick: () -> Unit,
) {
    Surface(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        color = WorkspaceSurface,
    ) {
        Row(
            Modifier.fillMaxWidth().heightIn(min = 64.dp).padding(horizontal = 14.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(icon, contentDescription = null, tint = tint,
                modifier = Modifier.size(36.dp).background(tint.copy(alpha = .14f), RoundedCornerShape(9.dp)).padding(8.dp))
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(title, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.SemiBold)
                Text(detail, style = MaterialTheme.typography.bodySmall, color = WorkspaceMuted)
            }
            Icon(Icons.AutoMirrored.Filled.ArrowForward, contentDescription = null, tint = tint, modifier = Modifier.size(18.dp))
        }
    }
}
