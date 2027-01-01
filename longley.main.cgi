#!/usr/bin/perl 

## --> Longley-Rice Path Loss Analysis, longley.main.cgi
## --> Green Bay Professional Packet Radio, www.gbppr.net

## This file Copyright 2003-2027 <gbppr@gbppr.net> under the GPL
## NO WARRANTY. Please send bug reports / patches / reports.

# Setup
#
select STDOUT;
$| = 1;

# User stuff
#
my $form = "./longley.cgi";

# Print MIME
#
print "Content-type:text/html\n\n";

# Draw me a web page
#
print <<EOF;
<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 3.2//EN">
<html>
<head>
<title>Longley-Rice Path Loss Analysis</title>
</head>
<body bgcolor="#D3D3D3" text="#000000" link="blue">
<font face="Helvetica">

<center>
<table border="10" cellpadding="10">
<tr>
<td bgcolor="#A3A3A3"><font size="12" face="Helvetica" color="#82007C"><b>Longley-Rice Path Loss Analysis</b></font></td>
</tr>

<tr>
<td bgcolor="#A3A3A3" align="center">A service of <a href="http://www.gbppr.net">GBPPR Radiation Laboratory</a></td>
</tr>
</table>
</center>

<br>

<center>
<p><a href="../pics/lon.jpg"><img src="../pics/lon.jpg" height="480" width="640" border="0" alt="line-of-sight"></a></p>
</center>

<br>
<table border="2" cellpadding="8">
<tr>
<td colspan="10" bgcolor="#7EBDE5" align="center"><font size="5"><b>Transmitter Site</b></font></td>
</tr>
</table>

<form action="$form" method="post">

<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Latitude:</b></td>
<td><input type="number" name="LAT1_D" min="0" max="60" value="44" step="1">&nbsp;&deg;&nbsp;
<input type="number" name="LAT1_M" min="0" max="59" value="31" step="1">&nbsp;'&nbsp;
<input type="number" name="LAT1_S" min="0" max="59.9" value="47.0" step="0.1">&nbsp;"</td>
<td><input type="radio" name="LAT1_val" value="North" checked>&nbsp;North&nbsp;&nbsp;
<input type="radio" name="LAT1_val" value="South">&nbsp;South</td>
</tr>

<tr>
<td align="right"><b>Longitude:</b></td>
<td><input type="number" name="LON1_D" min="0" max="180" value="88" step="1">&nbsp;&deg;&nbsp;
<input type="number" name="LON1_M" min="0" max="59" value="2" step="1">&nbsp;'&nbsp;
<input type="number" name="LON1_S" min="0" max="59.9" value="26.0" step="0.1">&nbsp;"</td>
<td><input type="radio" name="LON1_val" value="West" checked>&nbsp;West&nbsp;&nbsp;
<input type="radio" name="LON1_val" value="East">&nbsp;East</td>
</tr>

<tr>
<td align="right"><b>Transmitter Antenna Height (Center-of-Radiation)&nbsp;&nbsp;</b></td>
<td><input type="number" name="tx_ant_ht" min="1" max="2000" value="25" step="1">
<select name="tx_ant_ht_val">
<option selected>feet</option>
<option>meters</option></select>
<td>1 to 2000&nbsp;&nbsp;(Above Ground Level)</td>
</tr>

<tr>
<td align="right"><b>Highest Transmitted Frequency&nbsp;&nbsp;</b></td>                                                                                                                                                  
<td align="left"><input type="text" name="frq" size="5" value="2467">
<select name="frq_val">
<option selected>MHz</option>
<option>GHz</option>
</select></td>
<td>20 MHz to 24 GHz</td>
</tr>

<tr>
<td align="right"><b>Antenna Polarization&nbsp;&nbsp;</b></td>
<td align="left"><select name="polar">
<option>Horizontal</option>
<option selected>Vertical</option>
</select></td>
<td></td>
</tr>
</table>
</center>

<br><br>
<table border="2" cellpadding="8">
<tr>
<td colspan="10" bgcolor="#7EBDE5" align="center"><font size="4"><b>Receiver Information</b></font></td>
</tr>
</table>

<table border="1" cellpadding="6">
<tr>
<td align="right"><b>Receiver Antenna Height (Center-of-Radiation)&nbsp;&nbsp;</b></td>
<td><input type="number" name="rx_ant_ht" min="1" max="2000" value="10" step="1">
<select name="rx_ant_ht_val">
<option selected>feet</option>
<option>meters</option></select>
<td>1 to 2000&nbsp;&nbsp;(Above Ground Level)</td>
</tr>

<tr>
<td align="right"><b>Additional Ground Clutter&nbsp;&nbsp;</b></td>
<td><input type="number" name="gc" min="0" max="100" value="0" step="1">
<select name="gc_val">
<option selected>feet</option>
<option>meters</option></select></td>
<td>0 to 100</td>
</tr>
</table>

<br><br>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#7EBDE5" align="center"><font size="4"><b>Longley-Rice Environmental Parameters</b></font></td>
</tr>
</table>

<table border="1" cellpadding="6">
<tr>
<td align="right"><b><a href="http://ham-radio.com/k6sti/hfgc.htm" target="_blank">Ground Dielectric Constant</a></b></td>
<td><select name="diecon">
<option>81 : Salt Water</option>
<option>80 : Fresh Water</option>
<option>30 : Wet Ground</option>
<option>25 : Good Ground</option>
<option>20 : Pastoral, Low Hills, Rich Soil</option>
<option selected>15 : Average Ground, Farmland, Forest</option>
<option>13 : Pastoral, Medium Hills, Forestation</option>
<option>12 : Marshy Land, Flat Country, Densely Wooded</option>
<option>11 : Rocky Soil, Steep Hills, Mountainous</option>
<option>10 : Sandy, Dry, Flat, Coastal</option>
<option>5 : Industrial Areas, Residential Areas</option>
<option>4 : Poor Ground</option>
<option>3 : Heavy Industrial Areas, Very Dry Ground</option>
</select></td>
</tr>

<tr>
<td align="right"><b><a href="http://www.gbppr.net/pics/am_m3_usa.png" target="_blank">Ground Conductivity</a>&nbsp;&nbsp;</b></td>                                                                                 
<td align="left"><input type="number" name="earcon" min="0.5" max="30.0" value="8.0" step="0.1">
<a href="https://www.epa.gov/environmental-geophysics/electrical-conductivity-and-resistivity" target="_blank">milliSiemens per meter</a></td>
<td></td>
</tr>

<tr>
<td align="right"><b>Atmospheric Radio Refractive Index&nbsp;&nbsp;</b></td>
<td align="left"><input type="number" name="nunits" min="50" max="500" value="301" step="1">
<td><a href="https://www.itu.int/dms_pubrec/itu-r/rec/p/R-REC-P.453-11-201507-S!!PDF-E.pdf" target="_blank">ITU-R P.453-11</a></td>
</tr>

<tr>
<td align="right"><b>Select the Climate Type&nbsp;&nbsp;</b></td>
<td align="left"><select name="climate">
<option>Equatorial</option>
<option>Continental Subtropical</option>
<option>Maritime Subtropical</option>
<option>Desert</option>
<option selected>Continental Temperate</option>
<option>Maritime Temperate, Overland</option>
<option>Maritime Temperate, Oversea</option>
</select></td>
<td></td>
</tr>

<tr>
<td align="right"><b>Situation Variability&nbsp;&nbsp;</b></td>
<td align="left"><select name="sit"> 
<option>3%</option>
<option>10%</option>
<option>20%</option>
<option>30%</option>
<option>40%</option>
<option selected>50%</option>
<option>60%</option>
<option>70%</option>
<option>80%</option>
<option>90%</option>
<option>97%</option>
</select></td>
<td>Confidence</td>
</tr>

<tr>
<td align="right"><b>Time Variability&nbsp;&nbsp;</b></td>
<td align="left"><select name="time">
<option>3%</option>
<option>10%</option>
<option>20%</option>
<option>30%</option>
<option>40%</option>
<option>50%</option>
<option>60%</option>
<option>70%</option>
<option>80%</option>
<option selected>90%</option>
<option>97%</option>
</select></td>
<td>Reliability</td>
</tr>
</table>

<br><br>
<table border="2" cellpadding="6">
<tr>
<td colspan="10" bgcolor="#7EBDE5" align="center"><font size="4"><b>Miscellaneous</b></font></td>
</tr>
</table>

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
<option>NONE</option>
</select></td>
<td>(NONE for non-U.S.)</td>
</tr>

<tr>
<td align="right"><b>Coverage Radius&nbsp;&nbsp;</b></td>
<td><input type="number" name="coverage" min="1" max="100" value="30" step="1">
<select name="coverage_val">
<option selected>miles</option>
<option>kilometers</option>
</select></td>
<td></td>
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
<td align="right"><b>Effective Radiated Power&nbsp;&nbsp;</b></td>
<td><input type="number" name="erp" min="1" max="99999" value="100" step="0.1">
<select name="erp_val">
<option>dBm</option>
<option selected>watts</option>
<option>kilowatts</option>
</select></td>
<td></td>
</tr>


<tr>
<td align="right"><b>Select Output Image Quality&nbsp;&nbsp;</b></td>
<td align="left"><select name="quality">
<option selected>Low / Fast</option>
<option>High / Slow</option>
</select></td>
<td></td>
</tr>
</table>

<br>
<br>

<center>
<table border="2" cellpadding="10">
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
<li>Uses <a href="https://en.wikipedia.org/wiki/Shuttle_Radar_Topography_Mission">Shuttle Radar Topography Mission</a> elevation data for terrain generation.</li>

<li>Plotting done using <a href="http://www.gbppr.net/splat">SPLAT!</a> by <a href="http://www.qsl.net/kd2bd">John A. Magliacane</a> (KD2BD)</li>

<li>Ground clutter has the effect of raising the overall terrain by the specified amount, except over areas at sea-level and at the transmitting and receiving antenna locations.</li>

<li>Reception is usually described as LR(50/90).&nbsp;&nbsp;This is a 50% confidence that reception will be received 90% of the time.</li>

<li>Press <b><tt>Submit</tt></b> to see an example.&nbsp;&nbsp;<font color="red">Only press <b><tt>Submit</tt></b> once!</font>&nbsp;&nbsp;It can take awhile (minutes) for the plotting to complete.</li>
</ul>

<p><b>Other Analysis Programs</b></p>

<ul>
<li><a href="http://gbppr.ddns.net/path.main.cgi"><b>Microwave Radio Path Analysis</b></a></li>
<li><a href="http://gbppr.ddns.net/linesite.main.cgi"><b>Line-of-Sight Path Analysis</b></a></li>
</ul>
</blockquote>

</body>
</html>
EOF
