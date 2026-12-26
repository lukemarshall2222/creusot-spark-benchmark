package body P_Bst_Insert with SPARK_Mode is
   function Copy (Root : access constant Node) return Tree_Access is
   begin
      if Root = null then
         return null;
      else
         return new Node'
           (Key   => Root.Key,
            Left  => Copy (Root.Left),
            Right => Copy (Root.Right));
      end if;
   end Copy;

   procedure Insert (Root : in out Tree_Access; Key : Integer) is
   begin
      if Root = null then
         Root := new Node'(Key => Key, Left => null, Right => null);
      elsif Key < Root.Key then
         Insert (Root.Left, Key);
      elsif Key > Root.Key then
         Insert (Root.Right, Key);
      end if;
   end Insert;
end P_Bst_Insert;
