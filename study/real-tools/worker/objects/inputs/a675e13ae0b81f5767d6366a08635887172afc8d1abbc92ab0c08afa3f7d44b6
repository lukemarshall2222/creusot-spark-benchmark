package P_Insertion_Sort with SPARK_Mode is
   type Int_Array is array (Integer range <>) of Integer;

   function Remove_Last (Values : Int_Array) return Int_Array is
     (Values (Values'First .. Values'Last - 1))
     with Ghost,
          Pre => Values'Length > 0
            and then Values'Length <= 4_096
            and then Values'First > Integer'First;

   function Occurrences (Values : Int_Array; Item : Integer) return Natural is
     (if Values'Length = 0 then 0
      elsif Values (Values'Last) = Item then
        Occurrences (Remove_Last (Values), Item) + 1
      else Occurrences (Remove_Last (Values), Item))
     with Ghost,
          Pre => Values'Length <= 4_096
            and then Values'First > Integer'First,
          Subprogram_Variant => (Decreases => Values'Length),
          Post => Occurrences'Result <= Values'Length;

   function Same_Multiset (Left, Right : Int_Array) return Boolean is
     (Left'Length = Right'Length
      and then
        (for all Item in Integer =>
           Occurrences (Left, Item) = Occurrences (Right, Item)))
     with Ghost,
          Pre => Left'Length <= 4_096
            and then Right'Length <= 4_096
            and then Left'First > Integer'First
            and then Right'First > Integer'First;

   function Sorted (Values : Int_Array) return Boolean is
     (for all I in Values'Range =>
        (for all J in Values'Range =>
           (if I < J then Values (I) <= Values (J))))
     with Ghost;

   procedure Insertion_Sort
     (Values        : in out Int_Array;
      Result_Length : out Natural)
     with
       Pre  => Values'Length <= 4_096 -- SPARK-IS-BOUNDS / IS-1
         and then Values'First > Integer'First
         and then Values'Last < Integer'Last,
       Post => Result_Length = Values'Length -- SPARK-IS-LENGTH / IS-2
         and then Sorted (Values)            -- SPARK-IS-SORTED / IS-3
         and then Same_Multiset (Values, Values'Old); -- SPARK-IS-MULTISET / IS-4
end P_Insertion_Sort;
