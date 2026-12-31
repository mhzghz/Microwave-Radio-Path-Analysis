#!/usr/bin/perl
# Andrew Transmission Line Calculator - ILCALC.cgi
# Coax equation and coax average-power calculation are verified against ILCALC.
# Waveguide average-power lookup curves are transcribed from Andrew/CommScope
# specifications (and the user's checked ILCALC values for EW34/EW37). EW17,
# EW20, EW28 and EW240 are provisional pending comparison with the Andrew's ILCALC results.
# Attenuation is derived from the Andrew average-power factor divided by the interpolated average power.
use strict;
use warnings;
use FindBin;
use Digest::MD5 qw(md5_hex);
use Encode qw(decode encode);

my $DATA_FILE = "$FindBin::Bin/andrew1.dat";
my $MLOM_FILE = "$FindBin::Bin/andrew2.dat";
my $FT_PER_M = 3.280839895;
my @VSWR = ([1.0,1.00],[1.5,0.925],[2.0,0.80],[2.5,0.68],[3.0,0.605],[4.0,0.47]);
my %WG_MEASURED = (
  # Frequency MHz => equivalent average power kW. EW34/EW37 values were checked
  # against the user's ILCALC results. For other families, values are derived
  # from Andrew's published attenuation points and the DAT power factor.
  EW17  => [[1700,35.356522],[1800,39.475728],[1900,42.575916],[2000,44.928177],[2100,46.870317],[2200,48.404762],[2300,49.737003],[2400,50.825000]],
  EW20  => [[1900,24.144262],[2000,26.778182],[2100,28.878431],[2200,30.057143],[2300,31.336170],[2400,32.728889],[2500,33.472727],[2600,34.251163],[2700,35.066667]],
  EW28  => [[2600,12.822989],[2700,14.302564],[2800,15.494444],[2900,16.405882],[3000,17.431250],[3100,17.993548],[3200,18.593333],[3300,19.234483],[3400,19.571930]],
  EW240 => [[24000,0.304163],[24400,0.307921],[24800,0.311380],[25200,0.314610],[25600,0.317656],[26000,0.320474],[26400,0.323148]],
  EW34  => [[3100,12.38],[3200,12.91],[3300,13.37],[3500,14.11],[3700,14.69],[3800,14.93],[3900,15.15],[4000,15.34]],
  EW37  => [[3300,7.39],[3400,8.14],[3500,8.77],[3600,9.31],[3700,9.77],[3800,10.17],[3900,10.52],[4000,10.83],[4100,11.11],[4200,11.36],[4300,11.58]],
  EW43  => [[4400,9.526953],[4500,9.632925],[4600,9.741282],[4700,9.829739],[4800,9.919817],[4900,10.000000],[5000,10.069767]],
  EW52  => [[5600,5.685215],[5800,5.833605],[6000,5.964971],[6200,6.076466],[6400,6.170837]],
  EW63  => [[5925,4.449227],[6130,4.581717],[6330,4.692199],[6530,4.787265],[6730,4.871870],[6930,4.948392]],
  EW77  => [[7125,3.124279],[7330,3.201505],[7530,3.268239],[7730,3.326633],[7930,3.381385],[8130,3.428078],[8330,3.472028]],
  EW90  => [[10200,1.508934],[10400,1.530147],[10600,1.549510],[10800,1.567360],[11000,1.583576],[11200,1.599086],[11400,1.613307],[11600,1.626162]],
  EW132 => [[14400,0.842892],[14600,0.850558],[14800,0.857649],[15000,0.864496],[15200,0.870899]],
  EW180 => [[17700,0.537194],[18100,0.545650],[18500,0.553352],[18900,0.560415],[19300,0.566781],[19700,0.572696]],
  EW220 => [[21200,0.397800],[21600,0.401275],[22000,0.404473],[22400,0.407478],[22800,0.410232],[23200,0.412772],[23600,0.415140]],
);

sub esc { my $s=defined $_[0] ? $_[0] : ''; $s =~ s/&/&amp;/g; $s =~ s/</&lt;/g; $s =~ s/>/&gt;/g; $s =~ s/"/&quot;/g; $s =~ s/'/&#39;/g; return $s; }
sub num { defined($_[0]) && $_[0] ne '' && $_[0] =~ /^[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?$/ }
sub fmt { my ($v,$n)=@_; $n=2 unless defined $n; return sprintf("%.${n}f",$v); }
sub getv { defined $_[0]->{$_[1]} ? $_[0]->{$_[1]} : '' }
sub url_decode { my ($s)=@_; $s //= ''; $s =~ tr/+/ /; $s =~ s/%([0-9A-Fa-f]{2})/chr(hex($1))/eg; return $s; }
sub url_encode { my ($s)=@_; $s //= ''; $s =~ s/([^A-Za-z0-9_.~-])/sprintf('%%%02X',ord($1))/eg; return $s; }
sub parse_query {
  my %p; my $raw=$ENV{QUERY_STRING}//'';
  for my $pair (split /&/,$raw) { my ($k,$v)=split /=/,$pair,2; $k=url_decode($k); $v=url_decode($v); push @{$p{$k}},$v; }
  return %p;
}
sub read_db {
  my ($file)=@_; open my $fh,'<',$file or die "Cannot open $file: $!";
  my $h=<$fh>; die 'Database is empty' unless defined $h; chomp $h; $h =~ s/\r$//;
  my @head=split /\|/,$h,-1; pop @head while @head && $head[-1] eq '';
  my @out; while(my $line=<$fh>) { chomp $line; $line =~ s/\r$//; next unless length $line; my @v=split /\|/,$line,-1; my %r; for my $i (0..$#head) {$r{$head[$i]}=defined $v[$i]?$v[$i]:'';} push @out,\%r; }
  close $fh; return @out;
}
sub read_connector_db {
  my ($file)=@_; open my $fh,'<:raw',$file or die "Cannot open connector database: $!";
  my $header=<$fh>; die 'Connector database is empty' unless defined $header;
  $header=encode('UTF-8',decode('Windows-1252',$header)); chomp $header; $header =~ s/\r$//; my @head=split /\|/,$header,-1;
  my %index; @index{@head}=(0..$#head);
  my (%found,$inside);
  while (my $line=<$fh>) {
    $line=encode('UTF-8',decode('Windows-1252',$line)); chomp $line; $line =~ s/\r$//;
    if ($line =~ /^\[Connectors\]/) { $inside=1; next; }
    if ($line =~ /^\[Transmission Lines\]/) { last; }
    next unless $inside && length $line;
    my @v=split /\|/,$line,-1;
    my $pn=defined $index{PartNo} && defined $v[$index{PartNo}] ? $v[$index{PartNo}] : '';
    next unless $pn =~ /^[A-Za-z0-9][A-Za-z0-9._+\/-]{0,63}$/;
    my %r; for my $field (qw(BegFreq EndingFreq PartNo Desc USPrice ProdCat XRef SmartPartNo SecondXRef Install_Inst App_Briefs Instr_Bulletins Ref_Info)) {
      my $i=$index{$field}; $r{$field}=defined($i) && defined($v[$i]) ? $v[$i] : '';
    }
    push @{$found{$pn}},\%r;
  }
  close $fh; return %found;
}
sub product_key {
  my ($r)=@_; return md5_hex(join("\x1f",map {getv($r,$_)} ('T-Line Family','T-Line Part Number','Beginning Frequency','Ending Frequency',"Attenuation Factor 'E1'","Attenuation Factor 'E2'",'TlineAvgPowerFactor','TlineMaxPower')));
}
sub interpolate {
  my ($pts,$x)=@_; return undef unless @$pts;
  return undef if $x<$pts->[0][0] || $x>$pts->[-1][0];
  for my $i (0..$#$pts-1) { my ($x1,$y1)=@{$pts->[$i]}; my ($x2,$y2)=@{$pts->[$i+1]}; if($x >= $x1 && $x <= $x2) { return $y1 + ($y2-$y1)*(($x-$x1)/($x2-$x1)); } }
  return $pts->[-1][1] if $x==$pts->[-1][0]; return undef;
}
sub attenuation {
  my ($p,$f)=@_; my $type=uc getv($p,'TLine Cable Type');
  if ($type eq 'EW') { my $fam=getv($p,'T-Line Family'); return undef unless exists $WG_MEASURED{$fam}; my $avg=interpolate($WG_MEASURED{$fam},$f); return undef unless defined $avg && $avg>0; my $factor=0+getv($p,'TlineAvgPowerFactor'); return undef unless $factor>0; return $factor/$avg; }
  my $e1=0+getv($p,"Attenuation Factor 'E1'"); my $e2=0+getv($p,"Attenuation Factor 'E2'");
  return $e1*sqrt($f)+$e2*$f;
}
sub derate_factor {
  my ($v)=@_; return undef if $v<1 || $v>4;
  for my $i (0..$#VSWR-1) { my ($x1,$y1)=@{$VSWR[$i]}; my ($x2,$y2)=@{$VSWR[$i+1]}; return $y1+($y2-$y1)*(($v-$x1)/($x2-$x1)) if $v >= $x1 && $v <= $x2; }
  return 1 if $v==1; return $VSWR[-1][1] if $v==4; return undef;
}
sub product_label { my ($p)=@_; return getv($p,'T-Line Part Number').' ['.getv($p,'T-Line Family').'] '.getv($p,'Beginning Frequency').'-'.getv($p,'Ending Frequency').' MHz'; }
sub graph_svg {
  my ($title,$xlabel,$ylabel,$series,$xmin,$xmax,$kind)=@_; my $W=900; my $H=350; my ($L,$R,$T,$B)=(76,25,34,58); my $pw=$W-$L-$R; my $ph=$H-$T-$B;
  my $ymax=0; for my $s (@$series) { for my $pt (@{$s->{pts}}) { $ymax=$pt->[1] if $pt->[1]>$ymax; } }
  $ymax=1 if $ymax<=0; $ymax*=1.12; my @colors=('#00ffff','#ffff00','#00ff00','#ff80ff','#ff8080','#ffffff');
  my $out='<div class="chartbox"><svg viewBox="0 0 '.$W.' '.$H.'" role="img" aria-label="'.esc($title).'">';
  $out.='<text x="'.$L.'" y="20" font-size="15" font-weight="bold" fill="#00ff00">'.esc($title).'</text>';
  for my $i (0..5) { my $v=$ymax*$i/5; my $y=$T+$ph-($v/$ymax)*$ph; $out.='<line x1="'.$L.'" y1="'.$y.'" x2="'.($W-$R).'" y2="'.$y.'" stroke="#164016"/><text x="'.($L-10).'" y="'.($y+4).'" text-anchor="end" font-size="11" fill="#80c080">'.fmt($v,2).'</text>'; }
  for my $i (0..4) { my $v=$xmin+($xmax-$xmin)*$i/4; my $x=$L+$pw*$i/4; $out.='<line x1="'.$x.'" y1="'.$T.'" x2="'.$x.'" y2="'.($T+$ph).'" stroke="#102810"/><text x="'.$x.'" y="'.($T+$ph+22).'" text-anchor="middle" font-size="11" fill="#80c080">'.fmt($v,0).'</text>'; }
  my $ci=0; for my $s (@$series) { my $color=$colors[$ci++%@colors]; my $points=''; for my $pt (@{$s->{pts}}) { my ($xv,$yv)=@$pt; my $x=$L+$pw*($xv-$xmin)/($xmax-$xmin||1); my $y=$T+$ph-($yv/$ymax)*$ph; $points.=sprintf('%.1f,%.1f ',$x,$y); } $out.='<polyline points="'.$points.'" fill="none" stroke="'.$color.'" stroke-width="2.8" stroke-linejoin="round"/>'; }
  $out.='<line x1="'.$L.'" y1="'.$T.'" x2="'.$L.'" y2="'.($T+$ph).'" stroke="#00a000"/><line x1="'.$L.'" y1="'.($T+$ph).'" x2="'.($W-$R).'" y2="'.($T+$ph).'" stroke="#00a000"/>';
  $out.='<text x="'.($L+$pw/2).'" y="'.($H-12).'" text-anchor="middle" font-size="13" fill="#00ffff">'.esc($xlabel).'</text><text transform="translate(17 '.($T+$ph/2).') rotate(-90)" text-anchor="middle" font-size="13" fill="#00ffff">'.esc($ylabel).'</text></svg><div class="legend">';
  $ci=0; for my $s (@$series) { my $color=$colors[$ci++%@colors]; $out.='<span><i style="background:'.$color.'"></i>'.esc($s->{name}).'</span>'; }
  return $out.'</div></div>';
}

my $db_error=''; my @rows; eval {@rows=read_db($DATA_FILE);1} or $db_error=$@||'Database read error';
my (%products,%connectors);
# The standard EW17 record has its average-power factor and peak-power fields
# reversed in this DAT release: 1036 kW peak, 16.264 average-power factor.
for my $r (@rows) {
  if (getv($r,'T-Line Family') eq 'EW17' && getv($r,'T-Line Part Number') eq 'EW17'
      && num(getv($r,'TlineAvgPowerFactor')) && getv($r,'TlineAvgPowerFactor') > 100
      && num(getv($r,'TlineMaxPower')) && getv($r,'TlineMaxPower') < 100) {
    my $tmp=$r->{'TlineAvgPowerFactor'};
    $r->{'TlineAvgPowerFactor'}=$r->{'TlineMaxPower'};
    $r->{'TlineMaxPower'}=$tmp;
  }

  my $fam=getv($r,'T-Line Family'); next unless length $fam;
  my $key=product_key($r); $products{$key}//=$r;
  my $ct=getv($r,'Connector Type'); if(length $ct) { my @parts=grep {length} map {getv($r,"Part Number$_")} 1..6; $connectors{$key}{$ct}{parts}{$_}=1 for @parts; }
}
my %connector_info; my $connector_db_error='';
eval {%connector_info=read_connector_db($MLOM_FILE);1} or do { print STDERR "Connector database error: $@\n"; $connector_db_error='Connector descriptions are unavailable (andrew2.dat could not be read).'; };
my %q=parse_query();
my $connector_detail=($q{connector_detail} && defined $q{connector_detail}[0]) ? $q{connector_detail}[0] : '';
$connector_detail='' unless $connector_detail =~ /^[A-Za-z0-9][A-Za-z0-9._+\/-]{0,63}$/;
my @keys=sort { product_label($products{$a}) cmp product_label($products{$b}) } keys %products;
my $selected=($q{product} && @{$q{product}})?$q{product}[0]:''; $selected=$keys[0] if !length($selected)||!exists $products{$selected};
# Query By reproduces the original ILCALC media-family filter.
my $query_by=($q{query_by} && $q{query_by}[0] =~ /^(?:air|foam|ew)$/) ? $q{query_by}[0] : 'air';
my %query_type=(air=>'Air',foam=>'Foam',ew=>'EW');
# This interface analyzes one primary product at a time.
my $freq=($q{freq}&&num($q{freq}[0]))?$q{freq}[0]:850;
my $length=($q{length}&&num($q{length}[0]))?$q{length}[0]:100;
my $unit=($q{unit}&&$q{unit}[0] eq 'm')?'m':'ft';
my $feet=$unit eq 'm'?$length*$FT_PER_M:$length;
my $max_loss_raw=($q{max_loss} && defined $q{max_loss}[0]) ? $q{max_loss}[0] : '';
my $max_loss_active=length($max_loss_raw) && num($max_loss_raw) && $max_loss_raw >= 0;
my $max_loss_invalid=length($max_loss_raw) && !$max_loss_active;
# Query By first limits the cable medium; frequency lookup then limits to DAT coverage.
my $freq_filter=(($q{find_freq} && $q{find_freq}[0] eq '0') ? 0 : (($q{find_freq} && $q{find_freq}[0] eq '1') || ($q{freq_filter} && $q{freq_filter}[0] eq '1') ? 1 : 0));
my @display_keys = grep { getv($products{$_},'TLine Cable Type') eq $query_type{$query_by} } @keys;
if ($freq_filter || $max_loss_active) { @display_keys=grep { my $p=$products{$_}; my $lo=getv($p,'Beginning Frequency'); my $hi=getv($p,'Ending Frequency'); num($lo) && num($hi) && $freq >= $lo && $freq <= $hi } @display_keys; }
my $loss_unknown_count=0;
if ($max_loss_active) {
  @display_keys=grep {
    my $p=$products{$_}; my $a=attenuation($p,$freq);
    if (!defined($a) || $a <= 0) { $loss_unknown_count++; 0 }
    else { ($a*$feet/100) <= $max_loss_raw }
  } @display_keys;
}
$selected=$display_keys[0] if @display_keys && !grep { $_ eq $selected } @display_keys;
my @compare=@display_keys ? ($selected) : ();
my $vswr_raw=($q{vswr} && defined $q{vswr}[0] && length $q{vswr}[0])?$q{vswr}[0]:'1.0';
my $vswr_valid=($vswr_raw =~ /^\d+(?:\.\d)?$/ && $vswr_raw >= 1.0 && $vswr_raw <= 4.0);
my $vswr=$vswr_valid ? 0+$vswr_raw : 1.0;
$vswr=sprintf('%.1f',$vswr);
my $pin=($q{pin}&&num($q{pin}[0]))?$q{pin}[0]:100;
my $do_calc=($q{calc}&&$q{calc}[0] eq '1'); my $err=$db_error;
$err='Maximum Insertion Loss must be a non-negative number.' if $do_calc && $max_loss_invalid;
$err='Enter positive frequency, length and input power; VSWR must be between 1 and 4.' if $do_calc && (!$freq||$freq<=0||!$length||$length<=0||$pin<0||(!$vswr_valid || !defined derate_factor($vswr)));
my @selected_products=map {$products{$_}} @compare;
my @primary_connector_types=sort keys %{$connectors{$selected}||{}};
my $con1=($q{connector1}&&$q{connector1}[0])?$q{connector1}[0]:'';
my $con2=($q{connector2}&&$q{connector2}[0])?$q{connector2}[0]:'';
my @results; my @att_series; my @avg_series; my @length_series;
my ($global_min,$global_max)=(1e99,0);
for my $key (@compare) {
  my $p=$products{$key}; my ($lo,$hi)=(0+getv($p,'Beginning Frequency'),0+getv($p,'Ending Frequency')); next unless $hi>$lo;
  $global_min=$lo if $lo<$global_min; $global_max=$hi if $hi>$global_max;
  my (@ap,@pp); my ($plot_lo,$plot_hi)=($lo,$hi);
  if (uc(getv($p,'TLine Cable Type')) eq 'EW') {
    my $fam=getv($p,'T-Line Family');
    if (exists $WG_MEASURED{$fam}) {
      $plot_lo=$WG_MEASURED{$fam}[0][0] if $plot_lo<$WG_MEASURED{$fam}[0][0];
      $plot_hi=$WG_MEASURED{$fam}[-1][0] if $plot_hi>$WG_MEASURED{$fam}[-1][0];
    } else { $plot_hi=$plot_lo; }
  }
  if ($plot_hi>$plot_lo) {
    # Attenuation may be plotted over the full DAT range. Average power,
    # however, tends toward infinity as frequency approaches zero because
    # attenuation approaches zero. Start that graph at 5 MHz to avoid the
    # misleading low-frequency hook.
    for my $i (0..80) { my $f=$plot_lo+($plot_hi-$plot_lo)*$i/80; my $a=attenuation($p,$f); next unless defined $a && $a>0; push @ap,[$f,$a]; }
    my $avg_lo=$plot_lo<5 ? 5 : $plot_lo;
    if ($plot_hi>$avg_lo) {
      my $factor=0+getv($p,'TlineAvgPowerFactor');
      if ($factor>0) { for my $i (0..80) { my $f=$avg_lo+($plot_hi-$avg_lo)*$i/80; my $a=attenuation($p,$f); push @pp,[$f,$factor/$a] if defined $a && $a>0; } }
    }
  }
  if(@ap>1) { push @att_series,{name=>product_label($p),pts=>\@ap}; push @avg_series,{name=>product_label($p),pts=>\@pp} if @pp>1; }
  my $a=attenuation($p,$freq); my $inrange=($freq>=$lo && $freq<=$hi); my $df=derate_factor($vswr); my %res=(key=>$key,p=>$p,att=>$a,inrange=>$inrange);
  if($inrange && defined $a && $a>0) { my $loss=$a*$feet/100; my $factor=0+getv($p,'TlineAvgPowerFactor'); $res{loss}=$loss; $res{avg}=$factor/$a if $factor>0; $res{derated}=$res{avg}*$df if defined $res{avg} && defined $df; $res{peak}=getv($p,'TlineMaxPower'); $res{out}=$pin*(10**(-$loss/10)); }
  push @results,\%res;
  if($inrange && defined $a && $a>0) { my @lp; for my $j (0..40) {my $lf=$feet*2*$j/40; push @lp,[$lf,$pin*(10**(-$a*$lf/100/10))];} push @length_series,{name=>product_label($p),pts=>\@lp}; }
}
$global_min=0 if $global_min==1e99; $global_max=$global_min+1 if $global_max<=$global_min;
my @vspts=map {[$_->[0],$_->[1]*100]} @VSWR;
my $vs_series=[{name=>'Empirical Remaining Average Power',pts=>\@vspts}];
print "Content-Type: text/html; charset=UTF-8\r\n\r\n";
print '<!DOCTYPE HTML PUBLIC "-//W3C//DTD HTML 4.01 Transitional//EN" "http://www.w3.org/TR/html4/loose.dtd"><html lang="en"><head><meta http-equiv="Content-Type" content="text/html; charset=UTF-8"><title>Andrew Transmission Line Calculator</title><style>
/* Late-1990s HTML shell with a DOS/BBS engineering-console center panel. */
*{box-sizing:border-box}body{margin:8px;background:#c0c0c0;color:#000;font:16px "Times New Roman",Times,serif}header{max-width:1240px;margin:0 auto 12px;padding:10px 14px;background:#000;color:#00ff00;border:3px ridge #dfdfdf;font-family:Courier New,Courier,monospace}header h1{margin:0;font:bold 22px "Courier New",monospace;color:#00ff00;letter-spacing:1px}header p{margin:5px 0 0;color:#00ffff;font:13px Courier New,monospace}header .ascii-banner{margin:0 0 8px;color:#00ffff;font:bold 12px/1.15 Courier New,monospace;white-space:pre;overflow-x:auto}main{max-width:1240px;margin:0 auto;padding:0 2px}.panel{background:#000;color:#c0ffc0;border:3px ridge #dfdfdf;padding:14px;margin-bottom:12px;font:14px Courier New,Courier,monospace}h2{font:bold 17px Courier New,monospace;color:#ffff00;margin:0 0 12px;padding-bottom:5px;border-bottom:1px dashed #00a000}h3{color:#00ffff;font:bold 14px Courier New,monospace}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px}.product-choice{grid-column:1/-1}.product-choice select{width:100%;min-width:100%}.max-loss-field label{white-space:nowrap;font-size:12px}.short-field{max-width:145px}.short-field input{width:125px;max-width:100%}.frequency-field{max-width:190px}.frequency-field input{width:165px;max-width:100%}.query-buttons,.unit-buttons{display:flex;flex-wrap:wrap;gap:5px}.choice-button{display:inline-block;margin:0;padding:6px 10px;background:#c0c0c0;color:#000;border:2px outset #fff;font:bold 12px Courier New,monospace;cursor:pointer}.choice-button input{width:auto;margin:0 5px 0 0;vertical-align:middle}.choice-button:has(input:checked){background:#003300;color:#00ff00;border:2px inset #00ff00}.choice-button:has(input:checked) input{accent-color:#00ff00}.connector-row{grid-column:1/-1;display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}@media(max-width:480px){.connector-row{grid-template-columns:1fr}}label{display:block;font-weight:bold;font-size:13px;color:#00ffff;margin-bottom:5px}input,select{width:100%;padding:5px;border:2px inset #ddd;border-radius:0;background:#fff;color:#000;font:14px "Courier New",monospace}select[multiple]{height:145px}button{background:#c0c0c0;color:#000;border:2px outset #fff;border-radius:0;padding:5px 12px;font:bold 13px "Courier New",monospace;cursor:pointer;margin:10px 5px 0 0}button:active{border-style:inset}.note{font:12px/1.45 "Courier New",monospace;color:#a0dca0}.warning{background:#000;color:#ffff00;border:1px solid #ffff00;padding:10px;margin:10px auto;max-width:1240px;font:13px Courier New,monospace}.error{background:#300;color:#ff8080;border:1px solid #ff4040;padding:10px;margin-bottom:12px;font-weight:bold}.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:8px}.metric{background:#101010;border:1px solid #008000;padding:10px}.metric span{display:block;color:#00ffff;font-size:11px;margin-bottom:5px}.metric strong{font-size:18px;color:#00ff00;overflow-wrap:anywhere}.chartbox{overflow-x:auto;background:#000;border:1px solid #008000;padding:6px}.chartbox svg{width:100%;min-width:500px;height:auto;display:block}.legend{display:flex;flex-wrap:wrap;gap:8px 16px;margin:8px 0 0;font-size:11px;color:#c0ffc0}.legend span{display:inline-flex;align-items:center;gap:6px}.legend i{display:inline-block;width:19px;height:4px}table{border-collapse:collapse;width:100%;font:12px Courier New,monospace}th,td{text-align:left;padding:7px;border:1px solid #006000;vertical-align:top}th{background:#003000;color:#ffff00}td{color:#c0ffc0}footer{text-align:center;color:#333;font:12px Courier New,monospace;padding:8px 0 22px}a{color:#0000ee;text-decoration:underline}a:visited{color:#551a8b}@media(max-width:600px){header h1{font-size:17px}.panel{padding:10px}}
.pdf-toolbar{max-width:1240px;margin:0 auto 10px;text-align:right}
.pdf-button{background:#ffff00;color:#000;border:3px outset #fff;padding:8px 16px;font:bold 14px Courier New,monospace}
@media print{
 @page{size:landscape;margin:12mm}
 html,body{background:#fff!important;color:#000!important;margin:0!important;padding:0!important}
 header{background:#fff!important;color:#000!important;border:2px solid #000!important;max-width:none;break-after:avoid}
 header h1,header p,header .ascii-banner{color:#000!important}
 main{max-width:none!important;padding:0!important}
 .panel,.warning{background:#fff!important;color:#000!important;border:1px solid #555!important;box-shadow:none!important;break-inside:avoid-page}
 h2,h3,.note,label,.metric span,.metric strong,td,th,footer{color:#000!important}
 .metric{background:#fff!important;border:1px solid #777!important;break-inside:avoid}
 .chartbox{background:#fff!important;border:1px solid #777!important;overflow:visible!important;break-inside:avoid}
 .chartbox svg{width:100%!important;min-width:0!important;max-height:6.1in!important}
 .legend{color:#000!important}
 th{background:#eee!important}
 input,select{background:#fff!important;color:#000!important;border:0!important;padding:0!important;font-weight:bold!important;appearance:none;-webkit-appearance:none}
 form button,.pdf-toolbar{display:none!important}
 footer{padding-bottom:0}
}
</style><script type="text/javascript">function saveReportPDF(){window.print();}</script></head><body><header><pre class="ascii-banner">+--------------------------------------------------------------+
|  A N D R E W   /   I L C A L C   E N G I N E E R I N G       |
|  TRANSMISSION LINE ANALYSIS SYSTEM                 [ v2.0 ]  |
+--------------------------------------------------------------+</pre><h1>TRANSMISSION LINE CALCULATOR</h1><p>COAX / WAVEGUIDE  ::  ATTENUATION  ::  POWER  ::  VSWR</p></header><main>';
print '<div class="pdf-toolbar"><button type="button" class="pdf-button" onclick="saveReportPDF()">[ SAVE REPORT AS PDF ]</button></div>';
print '<section class="panel"><h2>Product and Calculation Inputs</h2><form method="get"><div class="grid">';
print '<div><label>Query By</label><div class="query-buttons"><label class="choice-button"><input type="radio" name="query_by" value="air"'.($query_by eq 'air'?' checked':'').' onclick="this.form.submit()">Air Coax</label><label class="choice-button"><input type="radio" name="query_by" value="foam"'.($query_by eq 'foam'?' checked':'').' onclick="this.form.submit()">Foam Coax</label><label class="choice-button"><input type="radio" name="query_by" value="ew"'.($query_by eq 'ew'?' checked':'').' onclick="this.form.submit()">Elliptical Waveguide</label></div></div>';
print '<div class="max-loss-field"><label for="max_loss">Max Insertion Loss (dB)</label><input id="max_loss" name="max_loss" type="number" step="0.01" min="0" placeholder="No limit" value="'.esc($max_loss_raw).'"></div>';
print '<div class="product-choice"><label for="product">Primary Product</label><select name="product" id="product">';
my %by_part;
for my $k (@display_keys) { my $pn=getv($products{$k},'T-Line Part Number'); $pn='(No part number)' unless length $pn; push @{$by_part{$pn}},$k; }
for my $pn (sort keys %by_part) {
  print '<optgroup label="'.esc($pn).'">';
  for my $k (@{$by_part{$pn}}) { my $p=$products{$k}; my $sel=$k eq $selected?' selected':''; my $label=getv($p,'T-Line Family').' · '.getv($p,'Beginning Frequency').'-'.getv($p,'Ending Frequency').' MHz'; print '<option value="'.esc($k).'"'.$sel.'>'.esc($label).'</option>'; }
  print '</optgroup>';
}
print '</select></div>';
if ($max_loss_invalid) { print '<p class="error" style="grid-column:1/-1">Maximum Insertion Loss must be a non-negative number in dB. The filter was not applied.</p>'; }
if ($max_loss_active) { print '<p class="note" style="grid-column:1/-1">Showing '.scalar(@display_keys).' cable records at or below '.fmt($max_loss_raw,2).' dB insertion loss at '.fmt($freq,2).' MHz over '.fmt($feet,2).' ft.'.($loss_unknown_count ? ' '.$loss_unknown_count.' records could not be evaluated because attenuation is not modeled at this frequency.' : '').'</p>'; }
if ($freq_filter) { print '<p class="note" style="grid-column:1/-1">'.(@display_keys ? scalar(@display_keys).' compatible product records cover '.fmt($freq,2).' MHz. Choose the cable model you want to calculate.' : 'No product in the database covers '.fmt($freq,2).' MHz. Try another frequency or show all products.').'</p>'; }
for my $f ([freq=>'Frequency (MHz)',$freq,'frequency-field'],[length=>'Line Length',$length,'short-field'],[pin=>'Input Power (W)',$pin,'short-field']) {print '<div class="'.$f->[3].'"><label for="'.$f->[0].'">'.$f->[1].'</label><input id="'.$f->[0].'" name="'.$f->[0].'" type="number" step="any" min="0" value="'.esc($f->[2]).'"></div>';}
print '<div class="short-field"><label for="vswr">VSWR</label><input id="vswr" name="vswr" type="number" step="0.1" min="1.0" max="4.0" value="'.esc(sprintf('%.1f',$vswr)).'"></div>'; 
print '<div><label>Length Units</label><div class="unit-buttons"><label class="choice-button"><input type="radio" name="unit" value="ft"'.($unit eq 'ft'?' checked':'').'>Feet</label><label class="choice-button"><input type="radio" name="unit" value="m"'.($unit eq 'm'?' checked':'').'>Meters</label></div></div>';
print '<div class="connector-row">';
for my $cn (['connector1','Connector #1',$con1],['connector2','Connector #2',$con2]) { print '<div><label for="'.$cn->[0].'">'.$cn->[1].' (informational)</label><select name="'.$cn->[0].'" id="'.$cn->[0].'"><option value="">Not selected</option>'; for my $ct (@primary_connector_types) { print '<option value="'.esc($ct).'"'.($cn->[2] eq $ct?' selected':'').'>'.esc($ct).'</option>'; } print '</select></div>'; }
print '</div></div><input type="hidden" name="calc" value="1"><input type="hidden" name="freq_filter" value="'.($freq_filter?'1':'0').'"><button type="submit" name="find_freq" value="1">Find Cables for This Frequency</button> <button type="submit" name="find_freq" value="0" formnovalidate>Show All Products</button> <button type="submit">Calculate Selected Cable</button> <button type="button" onclick="window.location.href=window.location.pathname">Reset</button></form><p class="note">Frequency lookup filters the primary-product list to records whose DAT beginning and ending frequencies include the entered MHz.&nbsp;&nbsp;Maximum Insertion Loss filters cables using attenuation at the entered frequency multiplied by the entered line length.&nbsp;&nbsp;Only models with a supported attenuation calculation can qualify; unmodeled waveguide families are excluded when this limit is used.&nbsp;&nbsp;Leave the limit blank for no insertion-loss filter.</p></section>';
print '<section class="panel"><h2>Calculation Results at '.fmt($freq,2).' MHz · Query By: '.esc($query_type{$query_by}).($max_loss_active ? ' · Maximum Insertion Loss: '.fmt($max_loss_raw,2).' dB' : '').'</h2>';
if ($max_loss_active && !@display_keys) { print '<p class="note">No cable records meet this insertion-loss limit at the selected frequency and line length. Increase the limit, shorten the line, or change frequency.</p>'; }
if($err){print '<div class="error">'.esc($err).'</div>';}
print '<div class="metrics">';
for my $res (@results) { my $p=$res->{p}; print '<div class="metric"><span>'.esc(product_label($p)).'</span>';
 if(!$res->{inrange}) {print '<strong>Outside Andrew DAT Range</strong>';}
 elsif(!defined $res->{att}) {print '<strong>Not yet modeled</strong>';}
 else {print '<strong>'.fmt($res->{att},4).' dB/100 ft</strong><span>Average Power: '.(defined $res->{avg}?fmt($res->{avg},2).' kW':'n/a').'</span><span>VSWR Derated: '.(defined $res->{derated}?fmt($res->{derated},2).' kW':'n/a').'</span><span>Peak Rating: '.esc(getv($p,'TlineMaxPower')).' kW</span><span>Total Line Loss: '.(defined $res->{loss}?fmt($res->{loss},3).' dB':'n/a').'</span><span>Output from '.fmt($pin,2).' W: '.(defined $res->{out}?fmt($res->{out},3).' W':'n/a').'</span>'; if (getv($p,'T-Line Family') =~ /^(?:EW17|EW20|EW28|EW240)$/) { print '<span style="color:#ffff00">PROVISIONAL: manufacturer reference curve; verify against ILCALC.</span>'; } }
 print '</div>'; }
print '</div><p class="note">The database average-power factor divided by attenuation gives the average-power rating.&nbsp;&nbsp;VSWR derating uses the current empirical interpolation table and is approximate.</p></section>';
if(@att_series){print '<section class="panel"><h2>Attenuation vs. Frequency</h2>'.graph_svg('Attenuation vs. Frequency','Frequency (MHz)','Attenuation (dB / 100 ft)',\@att_series,$global_min,$global_max).'</section>';}
if(@avg_series){print '<section class="panel"><h2>Average Power vs. Frequency</h2>'.graph_svg('Average Power vs. Frequency','Frequency (MHz)','Average Power (kW)',\@avg_series,($global_min<5?5:$global_min),$global_max).'</section>';}
print '<section class="panel"><h2>VSWR derating curve</h2>'.graph_svg('Empirical Remaining Average Power vs. VSWR','VSWR','Remaining Power (%)',$vs_series,1,4).'<p class="note">Approximate Measured Factors: 1.0 = 100%, 1.5 = 92.5%, 2.0 = 80%, 2.5 = 68%, 3.0 = 60.5%, 4.0 = 47%.&nbsp;&nbsp;No extrapolation is made outside VSWR 1–4.</p></section>';
if(@length_series){my $maxlen=$feet*2; print '<section class="panel"><h2>Output Power vs. Line Length</h2>'.graph_svg('Output Power vs. Line Length','Line Length (ft)','Output Power (W)',\@length_series,0,$maxlen).'<p class="note">Uses the selected frequency and input power, with cable attenuation only.&nbsp;&nbsp;Connector and mismatch losses are not included in this graph.</p></section>';}
my $primary=$products{$selected}; my $pkey=$selected; my @con=sort keys %{$connectors{$pkey}||{}};
if (@compare) {
print '<section class="panel"><h2>Selected product details and connector references</h2><div class="grid">';
for my $pair (['Family',getv($primary,'T-Line Family')],['Part Number',getv($primary,'T-Line Part Number')],['Cable Type',getv($primary,'TLine Cable Type')],['Size',getv($primary,'TlineSize')],['Diameter',getv($primary,'TlineDiameter')],['Frequency Range',getv($primary,'Beginning Frequency').'–'.getv($primary,'Ending Frequency').' MHz'],['E1',getv($primary,"Attenuation Factor 'E1'")],['E2',getv($primary,"Attenuation Factor 'E2'")],['Average Power Factor',getv($primary,'TlineAvgPowerFactor')],['Peak Power Rating',getv($primary,'TlineMaxPower').' kW']) {print '<div class="metric"><span>'.esc($pair->[0]).'</span><strong>'.esc($pair->[1]).'</strong></div>';}
print '</div><h3>Connector Options and Compatible Part Numbers</h3>'; if(@con) {
  print '<div style="overflow-x:auto"><table><thead><tr><th>Connector type</th><th>Part Numbers (click for details)</th></tr></thead><tbody>';
  for my $ct (@con) {
    my @parts=sort keys %{$connectors{$pkey}{$ct}{parts}}; my @links;
    for my $pn (@parts) {
      my $url='?connector_detail='.url_encode($pn).'&product='.url_encode($selected).'&query_by='.url_encode($query_by).'&freq='.url_encode($freq).'&length='.url_encode($length).'&unit='.url_encode($unit).'&pin='.url_encode($pin).'&vswr='.url_encode($vswr).'&max_loss='.url_encode($max_loss_raw).'&freq_filter='.($freq_filter?1:0).'&calc=1';
      push @links,'<a href="'.esc($url).'">'.esc($pn).'</a>';
    }
    print '<tr><td>'.esc($ct).'</td><td>'.(@links?join(', ',@links):'—').'</td></tr>';
  }
  print '</tbody></table></div>';
} else { print '<p class="note">No connector records for this product record.</p>'; }
if ($connector_detail ne '') {
  print '<section class="panel"><h2>Andrew Database - Connector Lookup: '.esc($connector_detail).'</h2>';
  my $matches=$connector_info{$connector_detail} || [];
  if (@$matches) {
    for my $cr (@$matches) {
      my $range=(length($cr->{BegFreq}) || length($cr->{EndingFreq})) ? $cr->{BegFreq}.'–'.$cr->{EndingFreq}.' MHz' : 'Not Specified';
      print '<div class="metric"><strong>'.esc($connector_detail).'</strong><p>'.esc($cr->{Desc}).'</p><span>Frequency Range: '.esc($range).'</span>';
      print '<span>Product Category: '.esc($cr->{ProdCat}).'</span>' if length $cr->{ProdCat};
      print '<span>Archived List Price : $'.esc($cr->{USPrice}).'</span>' if length $cr->{USPrice};
      print '<span>Cross-Reference: '.esc($cr->{XRef}).'</span>' if length $cr->{XRef};
      print '<span>Smart Part Number: '.esc($cr->{SmartPartNo}).'</span>' if length $cr->{SmartPartNo};
      print '<span>Additional Cross-Reference: '.esc($cr->{SecondXRef}).'</span>' if length $cr->{SecondXRef};
      print '</div>';
    }
  } elsif ($connector_db_error) { print '<p class="note">'.esc($connector_db_error).'</p>'; }
  else { print '<p class="note">No exact connector part-number match was found in andrew2.dat.</p>'; }
  print '</section>';
}
print '<p class="note">Connector selections are informational.&nbsp;&nbsp;No connector insertion loss is assumed.</p></section>';
}
print '<section class="panel"><h2>Calculation Method and Limitations</h2><p class="note"><b>Coax attenuation:</b> A = E1 × √f + E2 × f, with f in MHz and A in dB/100 ft. Average power = TlineAvgPowerFactor / A. Both have been checked against the original ILCALC outputs.</p><p class="note"><b>Waveguide:</b> EW34/EW37 use average-power points checked against your ILCALC results. EW17, EW20, EW28 and EW240 use published Andrew/CommScope attenuation tables and are provisional until checked against your ILCALC version. EW43, EW52, EW63, EW77, EW90, EW132, EW180 and EW220 use Andrew-published attenuation tables. Manufacturer attenuation points are converted to equivalent average-power points using the DAT power factor; attenuation is calculated as A = TlineAvgPowerFactor / average-power rating. The standard EW17 DAT row has its average-power factor and peak-power fields reversed, so the script corrects those two fields when loading that row. E1/E2 are not used for elliptical waveguide because their waveguide-specific meaning has not been established. No extrapolation is made beyond the published table points.</p><p class="note"><b>Line loss:</b> total attenuation = A × length(ft)/100. Output power = input power × 10^(−loss/10). The current model excludes connector loss, temperature, installation effects and impedance-mismatch loss except for the separate empirical VSWR power derating.</p></section><footer>GBPPR Radiation Laboratory</footer></main>';

print '<hr>';
print '<blockquote>';
print '<font face="Helvetica">';
print '<ul>';
print '<li><a href="andrew3.html"><b>Andrew Connector/Coax Database</b></a></li>';
print '</ul>';
print '</body></html';
