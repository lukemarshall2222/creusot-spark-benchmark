package body Binary_Search with SPARK_Mode is
   procedure Prove_Less_Equal_Transitive
     (Left, Middle, Right : Integer)
   with
     Ghost,
     Pre  => Left <= Middle and then Middle <= Right,
     Post => Left <= Right
   is
   begin
      null;
   end Prove_Less_Equal_Transitive;

   procedure Prove_Lower_Eliminated
     (Values : Integer_Array;
      Low    : Integer;
      Mid    : Integer;
      Target : Integer)
   with
     Ghost,
     Pre  => Low in Values'Range
       and then Low >= 0
       and then Mid in Values'Range
       and then Low <= Mid
       and then Target > Integer'First
       and then Values (Mid) <= Target - 1
       and then Is_Sorted (Values),
     Post =>
       (for all I in Low .. Mid => Values (I) <= Target - 1)
   is
      I : Integer := Mid;
   begin
      while I > Low loop
         pragma Loop_Invariant (I in Low .. Mid);
         pragma Loop_Invariant (Is_Sorted (Values));
         pragma Loop_Invariant
           (for all J in I .. Mid => Values (J) <= Target - 1);
         pragma Loop_Variant (Decreases => I);
         pragma Assert (Values'Length > 1);
         pragma Assert (I - 1 in Values'Range);
         pragma Assert (Values (I - 1) <= Values (I));
         Prove_Less_Equal_Transitive
           (Values (I - 1), Values (I), Target - 1);
         I := I - 1;
      end loop;
   end Prove_Lower_Eliminated;

   procedure Prove_Upper_Eliminated
     (Values : Integer_Array;
      Mid    : Integer;
      High   : Integer;
      Target : Integer)
   with
     Ghost,
     Pre  => Mid in Values'Range
       and then Mid >= 0
       and then High in Values'Range
       and then High < Integer'Last
       and then Mid <= High
       and then Target < Integer'Last
       and then Target + 1 <= Values (Mid)
       and then Is_Sorted (Values),
     Post =>
       (for all I in Mid .. High => Target + 1 <= Values (I))
   is
      I : Integer := Mid;
   begin
      while I < High loop
         pragma Loop_Invariant (I in Mid .. High);
         pragma Loop_Invariant (Is_Sorted (Values));
         pragma Loop_Invariant
           (for all J in Mid .. I => Target + 1 <= Values (J));
         pragma Loop_Variant (Increases => I);
         pragma Assert (Values'Length > 1);
         pragma Assert (I + 1 in Values'Range);
         pragma Assert (Values (I) <= Values (I + 1));
         Prove_Less_Equal_Transitive
           (Target + 1, Values (I), Values (I + 1));
         I := I + 1;
      end loop;
   end Prove_Upper_Eliminated;

   function Search (Values : Integer_Array; Target : Integer) return Integer is
      Left_Bound  : Integer := Values'First;
      Right_Bound : Integer := Values'Last;
   begin
      if Values'Length = 0 then
         return -1;
      end if;
      while Left_Bound <= Right_Bound loop
         pragma Loop_Invariant (Is_Sorted (Values));
         pragma Loop_Invariant (Left_Bound >= Values'First and then Left_Bound <= Values'Last + 1);
         pragma Loop_Invariant (Right_Bound >= Values'First - 1 and then Right_Bound <= Values'Last);
         pragma Loop_Invariant (for all I in Values'First .. Left_Bound - 1 => Values (I) < Target);
         pragma Loop_Invariant (for all I in Right_Bound + 1 .. Values'Last => Values (I) > Target);
         pragma Loop_Variant (Increases => Left_Bound, Decreases => Right_Bound);
         declare
            Midpoint : constant Integer := Left_Bound + (Right_Bound - Left_Bound) / 2;
         begin
            if Values (Midpoint) = Target then
               return Midpoint;
            elsif Values (Midpoint) < Target then
               Prove_Lower_Eliminated (Values, Left_Bound, Midpoint, Target);
               Left_Bound := Midpoint + 1;
            else
               Prove_Upper_Eliminated (Values, Midpoint, Right_Bound, Target);
               Right_Bound := Midpoint - 1;
            end if;
         end;
      end loop;
      return -1;
   end Search;
end Binary_Search;
