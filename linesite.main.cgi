#!/usr/bin/perl 

## --> Line-of-Sight Path Analysis, linesite.super.main.cgi
## --> Green Bay Professional Packet Radio, www.gbppr.net

## This file Copyright 2003-2026 <gbppr@gbppr.net> under the GPL
## NO WARRANTY. Please send bug reports / patches / reports.

# Setup
#
select STDOUT;
$| = 1;

# User stuff
#
my $pic = "../pics/los.jpg";
my $form = "./linesite.cgi";

# Print MIME
#
print "Content-type:text/html\n\n";

# Draw me a web page
#
print <<EOF;
<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 3.2//EN">
<html>
<head>
<title>Line-of-Sight Path Analysis</title>
<script>
function checkSiteSpread() {
  var f = document.forms[0];
  var sites = [];
  for (var i = 1; i <= 4; i++) {
    var ld = f['LAT' + i + '_D'].value.trim();
    var lm = f['LAT' + i + '_M'].value.trim();
    var ls = f['LAT' + i + '_S'].value.trim();
    var nd = f['LON' + i + '_D'].value.trim();
    var nm = f['LON' + i + '_M'].value.trim();
    var ns = f['LON' + i + '_S'].value.trim();
    if (!ld && !lm && !ls && !nd && !nm && !ns) continue;
    var lat = (parseFloat(ld || 0) + parseFloat(lm || 0) / 60 + parseFloat(ls || 0) / 3600);
    var lon = (parseFloat(nd || 0) + parseFloat(nm || 0) / 60 + parseFloat(ns || 0) / 3600);
    if (i > 1 && lat === 0 && lon === 0) continue;
    if (f['LAT' + i + '_val'].value === 'South') lat = -lat;
    if (f['LON' + i + '_val'].value === 'West')  lon = -lon;
    sites.push({ name: 'Site ' + i, lat: lat, lon: lon });
  }
  var rad = Math.PI / 180;
  for (var a = 0; a < sites.length - 1; a++) {
    for (var b = a + 1; b < sites.length; b++) {
      var p1 = sites[a].lat * rad, p2 = sites[b].lat * rad;
      var dp = (sites[b].lat - sites[a].lat) * rad;
      var dl = (sites[b].lon - sites[a].lon) * rad;
      var h = Math.sin(dp / 2) * Math.sin(dp / 2) + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) * Math.sin(dl / 2);
      var mi = 3958.7613 * 2 * Math.atan2(Math.sqrt(h), Math.sqrt(1 - h));
      if (mi >= 100) {
        alert(sites[a].name + ' and ' + sites[b].name + ' are ' + mi.toFixed(1) + ' miles apart. Maximum allowed separation is 100 miles.');
        return false;
      }
    }
  }
  return true;
}
</script>
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">

<center>
<table border="10" cellpadding="10">
<tr>
<td bgcolor="#A3A3A3"><font size="12" face="Helvetica" color="#82007C"><b>Line-of-Sight Path Analysis</b></font></td>
</tr>

<tr>
<td bgcolor="#A3A3A3" align="center">A service of <a href="http://www.gbppr.net">GBPPR Radiation Laboratory</a></td>
</tr>
</table>
</center>

<br>

<center>
<p><a href="../pics/example/LOSMap.png"><img src="$pic" height="480" width="640" border="0" alt="line-of-sight"></a></p>
</center>

<form action="$form" method="post" onsubmit="return checkSiteSpread();">

<br>
<center>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#00FF00" align="center"><font size="4"><b>Transmitter Site One</b></font></td>
</tr>
</table>
</center>
<br>

<center>
<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Latitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LAT1_D" size="2" value="44">&nbsp;&deg;&nbsp;
<input type="text" name="LAT1_M" size="2" value="31">&nbsp;'&nbsp;
<input type="text" name="LAT1_S" size="3" value="53">&nbsp;"&nbsp;
<input type="radio" name="LAT1_val" value="North" checked>&nbsp;&nbsp;North
<input type="radio" name="LAT1_val" value="South">&nbsp;&nbsp;South</td>
</tr>

<tr>
<td align="right"><b>Longitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LON1_D" size="2" value="87">&nbsp;&deg;&nbsp;
<input type="text" name="LON1_M" size="2" value="55">&nbsp;'&nbsp;
<input type="text" name="LON1_S" size="3" value="17.5">&nbsp;"&nbsp;
<input type="radio" name="LON1_val" value="West" checked>&nbsp;&nbsp;West
<input type="radio" name="LON1_val" value="East">&nbsp;&nbsp;East</td>
</tr>

<tr>
<td align="right"><b>Antenna Height (AGL)&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="tx1_ant_ht" size="4" value="30">
<select name="tx1_ant_ht_val">
<option selected>feet</option>
<option>meters</option>
</select>&nbsp;&nbsp;Center-of-Radiation</td>
</tr>
</table>
</center>

<br>
<center>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#00FFFF" align="center"><font size="4"><b>Transmitter Site Two</b></font></td>
</tr>
</table>
</center>
<br>

<center>
<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Latitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LAT2_D" size="2" value="">&nbsp;&deg;&nbsp;
<input type="text" name="LAT2_M" size="2" value="">&nbsp;'&nbsp;
<input type="text" name="LAT2_S" size="3" value="">&nbsp;&quot;&nbsp;
<input type="radio" name="LAT2_val" value="North" checked>&nbsp;&nbsp;North
<input type="radio" name="LAT2_val" value="South">&nbsp;&nbsp;South</td>
</tr>

<tr>
<td align="right"><b>Longitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LON2_D" size="2" value="">&nbsp;&deg;&nbsp;
<input type="text" name="LON2_M" size="2" value="">&nbsp;'&nbsp;
<input type="text" name="LON2_S" size="3" value="">&nbsp;&quot;&nbsp;
<input type="radio" name="LON2_val" value="West" checked>&nbsp;&nbsp;West
<input type="radio" name="LON2_val" value="East">&nbsp;&nbsp;East</td>
</tr>

<tr>
<td align="right"><b>Antenna Height (AGL)&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="tx2_ant_ht" size="4" value="">
<select name="tx2_ant_ht_val">
<option selected>feet</option>
<option>meters</option>
</select>&nbsp;&nbsp;Center-of-Radiation</td>
</tr>
</table>
</center>

<br>
<center>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#9370DB" align="center"><font size="4"><b>Transmitter Site Three</b></font></td>
</tr>
</table>
</center>
<br>

<center>
<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Latitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LAT3_D" size="2" value="">&nbsp;&deg;&nbsp;
<input type="text" name="LAT3_M" size="2" value="">&nbsp;'&nbsp;
<input type="text" name="LAT3_S" size="3" value="">&nbsp;&quot;&nbsp;
<input type="radio" name="LAT3_val" value="North" checked>&nbsp;&nbsp;North
<input type="radio" name="LAT3_val" value="South">&nbsp;&nbsp;South</td>
</tr>

<tr>
<td align="right"><b>Longitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LON3_D" size="2" value="">&nbsp;&deg;&nbsp;
<input type="text" name="LON3_M" size="2" value="">&nbsp;'&nbsp;
<input type="text" name="LON3_S" size="3" value="">&nbsp;&quot;&nbsp;
<input type="radio" name="LON3_val" value="West" checked>&nbsp;&nbsp;West
<input type="radio" name="LON3_val" value="East">&nbsp;&nbsp;East</td>
</tr>

<tr>
<td align="right"><b>Antenna Height (AGL)&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="tx3_ant_ht" size="4" value="0">
<select name="tx3_ant_ht_val">
<option selected>feet</option>
<option>meters</option>
</select>&nbsp;&nbsp;Center-of-Radiation</td>
</tr>
</table>
</center>

<br>
<center>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#FF8247" align="center"><font size="4"><b>Transmitter Site Four</b></font></td>
</tr>
</table>
</center>
<br>

<center>
<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Latitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LAT4_D" size="2" value="">&nbsp;&deg;&nbsp;
<input type="text" name="LAT4_M" size="2" value="">&nbsp;'&nbsp;
<input type="text" name="LAT4_S" size="3" value="">&nbsp;&quot;&nbsp;
<input type="radio" name="LAT4_val" value="North" checked>&nbsp;&nbsp;North
<input type="radio" name="LAT4_val" value="South">&nbsp;&nbsp;South</td>
</tr>

<tr>
<td align="right"><b>Longitude&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="LON4_D" size="2" value="">&nbsp;&deg;&nbsp;
<input type="text" name="LON4_M" size="2" value="">&nbsp;'&nbsp;
<input type="text" name="LON4_S" size="3" value="">&nbsp;&quot;&nbsp;
<input type="radio" name="LON4_val" value="West" checked>&nbsp;&nbsp;West
<input type="radio" name="LON4_val" value="East">&nbsp;&nbsp;East</td>
</tr>

<tr>
<td align="right"><b>Antenna Height (AGL)&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="tx4_ant_ht" size="4" value="0">
<select name="tx4_ant_ht_val">
<option selected>feet</option>
<option>meters</option>
</select>&nbsp;&nbsp;Center-of-Radiation</td>
</tr>
</table>
</center>

<br>
<center>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#7EBDE5" align="center"><font size="4"><b>Receiver &amp; Environmental Information</b></font></td>
</tr>
</table>
</center>
<br>

<center>
<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Select Your State for City and County Plotting&nbsp;&nbsp;</b></td>
<td align="left"><select name="geo">
<option>NONE</option>
<option>AK</option>
<option>AL</option>
<option>AZ</option>
<option>AR</option>
<option>CA</option>
<option>CO</option>
<option>CT</option>
<option>DE</option>
<option>FL</option>
<option>GA</option>
<option>HI</option>
<option>ID</option>
<option>IL</option>
<option>IN</option>
<option>IA</option>
<option>KS</option>
<option>KY</option>
<option>LA</option>
<option>ME</option>
<option>MD</option>
<option>MA</option>
<option>MI</option>
<option>MN</option>
<option>MS</option>
<option>MO</option>
<option>MT</option>
<option>NE</option>
<option>NV</option>
<option>NH</option>
<option>NJ</option>
<option>NM</option>
<option>NY</option>
<option>NC</option>
<option>ND</option>
<option>OH</option>
<option>OK</option>
<option>OR</option>
<option>PA</option>
<option>RI</option>
<option>SC</option>
<option>SD</option>
<option>TN</option>
<option>TX</option>
<option>UT</option>
<option>VT</option>
<option>VA</option>
<option>WA</option>
<option>WV</option>
<option selected>WI</option>
<option>WY</option>
<option>DC</option>
</select>&nbsp;&nbsp;(NONE for non-U.S.)</td>
</tr>

<tr>
<td align="right"><b>Receiver Antenna Height (AGL)&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="rx_ant_ht" size="4" value="6">
<select name="rx_ant_ht_val">
<option selected>feet</option>
<option>meters</option>
</select>&nbsp;&nbsp;Center-of-Radiation</td>
</tr>

<tr>
<td align="right"><b>Select the Effective Earth Radius, K-Factor&nbsp;&nbsp;</b></td>
<td align="left"><select name="k">
<option>5/12</option>
<option>1/2</option>
<option>2/3</option>
<option>1.0</option>
<option>7/6</option>
<option selected>4/3</option>
<option>5/3</option>
<option>7/4</option>
<option>2.0</option>
<option>4.0</option>
<option>Infinity</option>
</select></td>
</tr>

<tr>
<td align="right"><b>Coverage Radius (max 100 mi)&nbsp;&nbsp;</b></td>
<td align="left"><input type="text" name="coverage" size="4" value="20">
<select name="coverage_val">
<option selected>miles</option>
<option>kilometers</option>
</select></td>
</tr>
</table>
</center>

<br>
<br>

<center>
<table border="2" cellpadding="8">
<tr>
<td bgcolor="#3240A8"><input type="submit" value="Submit"></td>
<td bgcolor="#3240A8"><input type="reset" value="Clear"></td>
</tr>
</table>
</center>
</form>

<br>
<br>

<blockquote>
<ul>
<li>Enter up to four different transmitter locations.</li>

<li>Uses <a href="https://en.wikipedia.org/wiki/Shuttle_Radar_Topography_Mission">Shuttle Radar Topography Mission</a> elevation data for terrain generation.</li>

<li>Plotting done using <a href="http://www.gbppr.net/splat">SPLAT!</a> by <a href="http://www.qsl.net/kd2bd">John A. Magliacane</a> (KD2BD)</li>

<li><a href="https://en.wikipedia.org/wiki/Line-of-sight_propagation#Atmospheric_refraction">K-Factor</a> of <font color="maroon"><tt>1.0</tt></font> is the true Earth radius and <font color="maroon"><tt>Infinity</tt></font> is a flat Earth.&nbsp;&nbsp;Radio waves tend to "travel farther" than optical waves due to atmospheric refraction.&nbsp;&nbsp;A K-Factor less than 1.0 means the RF path bends <i>upwards</i> into the atmosphere, while a K-Factor greater than 1.0 mean it bends downward.&nbsp;&nbsp;A K-Factor of <font color="maroon"><tt>4/3</tt></font> (1.333) is often used as a compromise.</li>
<li>100-mile maximum separation between sites and automatic USGS 3DEP LiDAR modes (<= 5 mi 2 m DSM, 5–20 mi bare-earth DTM).</li>
<li>Press <b><tt>Submit</tt></b> to see an example.&nbsp;&nbsp;<font color="red">Only press <b><tt>Submit</tt></b> once!</font>&nbsp;&nbsp;It will take awhile for the plotting to complete.</li>
</ul>

<p><b>Other Analysis Programs</b></p>

<ul>
<li><a href="http://gbppr.ddns.net/path.main.cgi"><b>Microwave Radio Path Analysis</b></a></li>
<li><a href="http://gbppr.ddns.net/longley.main.cgi"><b>Longley-Rice Path Loss Analysis</b></a></li>
</ul>
</blockquote>

</body>
</html>
EOF
